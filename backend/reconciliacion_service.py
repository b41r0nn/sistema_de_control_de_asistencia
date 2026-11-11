"""
backend/reconciliacion_service.py
Marcas cuyo código no tiene credencial conocida, y cómo asociarlas.

Tarea 9 del plan 2026-11-10-plataforma-multibiometrico. Alimenta la pantalla
«Marcas sin Empleado Asociado», que ya existía en Administración.

QUÉ CAMBIA RESPECTO A ANTES
La pantalla resolvía POR NOMBRE: mostraba las marcas cuyo `nombre_empleado`
no coincidía con ningún `Empleado`. Eso tenía dos problemas. Uno, el nombre
lo pone el aparato, así que un acento distinto o un apellido invertido
convertía a un empleado perfectamente dado de alta en «sin asociar». Dos, no
servía para nada con varios equipos: no decía de qué aparato venía la marca,
y sin eso no se puede crear la credencial.

Ahora el criterio es el que de verdad decide el cálculo: **un código sin
credencial para su dispositivo**. Es exactamente lo que `identidad_service`
no puede resolver, así que la pantalla muestra, por construcción, todo lo que
se está quedando fuera de los informes y nada más.

LA FUSIÓN ES UN ACTO HUMANO
Aquí no se adivina. No se propone un empleado por parecido de nombre ni se
asocia nada automáticamente (§8.3). El nombre que informó el aparato se
muestra solo para que la persona que decide tenga con qué decidir.
"""
from sqlalchemy import func

from .models import Empleado, EmpleadoCredencial, RegistroAsistencia


def marcas_sin_credencial(db, limite=500):
    """Los códigos que no resuelven a ninguna persona, agrupados.

    Devuelve una fila por `(dispositivo, código)` con el nombre que informó el
    aparato, cuántas marcas hay y la última fecha, que es lo que permite
    priorizar: un código con 40 marcas en el último mes es alguien que está
    fichando a diario y no aparece en ningún informe.
    """
    conocidas = db.query(
        EmpleadoCredencial.dispositivo_id,
        EmpleadoCredencial.codigo_en_equipo,
    ).all()
    pares_conocidos = set(conocidas)
    codigos_conocidos = {c for _, c in conocidas}

    filas = (
        db.query(
            RegistroAsistencia.dispositivo_id,
            RegistroAsistencia.empleado_id,
            func.max(RegistroAsistencia.nombre_empleado).label("nombre"),
            func.count(RegistroAsistencia.id).label("marcas"),
            func.max(RegistroAsistencia.fecha).label("ultima"),
        )
        .filter(RegistroAsistencia.empleado_id.isnot(None),
                RegistroAsistencia.empleado_id != "")
        .group_by(RegistroAsistencia.dispositivo_id,
                  RegistroAsistencia.empleado_id)
        .order_by(func.max(RegistroAsistencia.fecha).desc())
        .limit(limite)
        .all()
    )

    sin_credencial = []
    for f in filas:
        if f.dispositivo_id is not None:
            if (f.dispositivo_id, f.empleado_id) in pares_conocidos:
                continue
        else:
            # Marca sin dispositivo: mismo criterio que el respaldo
            # transitorio de `identidad_service`. Si el código es conocido en
            # algún aparato, se da por resuelta y no se muestra.
            if f.empleado_id in codigos_conocidos:
                continue
        sin_credencial.append({
            "dispositivo_id": f.dispositivo_id,
            "codigo": f.empleado_id,
            "nombre_en_dispositivo": f.nombre,
            "marcas": f.marcas,
            "ultima_marca": f.ultima.isoformat() if f.ultima else None,
        })
    return sin_credencial


def asociar_codigo(db, dispositivo_id, codigo, empleado_id=None, nombre_nuevo=None):
    """Crea la credencial que liga un código suelto con una persona.

    Se indica `empleado_id` para asociarlo a alguien que ya existe, o
    `nombre_nuevo` para crear la persona en el mismo paso. Nunca las dos.

    En cuanto la credencial existe, las marcas de ese código **ya contaban**:
    no hay que reprocesar nada, porque la resolución es en tiempo de consulta.
    Esa es la ventaja de no haber escrito el `empleado_id` resuelto en cada
    registro.

    Devuelve la credencial creada.
    """
    if not codigo:
        raise ValueError("Hace falta el código del aparato.")
    if dispositivo_id is None:
        raise ValueError(
            "Hace falta saber de qué dispositivo viene el código: el mismo "
            "código puede ser de dos personas en aparatos distintos."
        )
    if (empleado_id is None) == (nombre_nuevo is None):
        raise ValueError(
            "Indicá un empleado existente o un nombre nuevo, no ambos ni "
            "ninguno."
        )

    ya = (
        db.query(EmpleadoCredencial)
        .filter(EmpleadoCredencial.dispositivo_id == dispositivo_id,
                EmpleadoCredencial.codigo_en_equipo == codigo)
        .first()
    )
    if ya is not None:
        raise ValueError(
            f"El código {codigo} ya está asociado a {ya.empleado.nombre} en "
            f"ese dispositivo."
        )

    if empleado_id is not None:
        empleado = db.get(Empleado, empleado_id)
        if empleado is None:
            raise ValueError(f"No existe el empleado {empleado_id}")
    else:
        nombre = nombre_nuevo.strip()
        if not nombre:
            raise ValueError("El nombre no puede estar vacío.")
        # `employee_id` se rellena con el código solo si la persona es nueva y
        # la columna está libre. Es la columna heredada, que desaparece cuando
        # nadie la lea; la identidad real la da la credencial.
        libre = (
            db.query(Empleado)
            .filter(Empleado.employee_id == codigo)
            .first()
            is None
        )
        empleado = Empleado(
            employee_id=codigo if libre else None,
            nombre=nombre,
            activo=True,
        )
        db.add(empleado)
        db.flush()

    cred = EmpleadoCredencial(
        empleado_id=empleado.id,
        dispositivo_id=dispositivo_id,
        codigo_en_equipo=codigo,
    )
    db.add(cred)
    db.commit()
    return cred
