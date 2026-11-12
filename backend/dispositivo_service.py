"""
backend/dispositivo_service.py
Alta, edición y baja de dispositivos.

Tarea 8 del plan 2026-11-10-plataforma-multibiometrico. La API y la prueba de
conexión se añaden encima en las Tareas 12 y 13.

EL PROBLEMA QUE RESUELVE ESTE MÓDULO
La unicidad de los registros se ancla al NÚMERO DE SERIE del aparato y no a su
identificador interno (§8.4). Pero una restricción de unicidad no puede
abarcar dos tablas, y la serie vive en `dispositivos`, no en cada registro.

El anclaje se consigue de otra forma: haciendo que `dispositivo_id` sea
ESTABLE para un aparato dado. Si un administrador borra un dispositivo y lo
vuelve a crear, la fila tiene que ser la misma; si fuera nueva, la siguiente
extracción volvería a bajar todo su histórico con otro `dispositivo_id` y la
restricción no lo reconocería como duplicado. El resultado serían marcas
dobles en los informes y en la nómina.

De ahí las dos reglas:
  1. Dar de alta un dispositivo cuya serie ya existe REUTILIZA la fila.
  2. El borrado es LÓGICO (`activo = False`), nunca físico: los registros de
     asistencia referencian el dispositivo.
"""
from zoneinfo import ZoneInfo, available_timezones

from .adaptadores import capacidades_de, tipos_registrados
from .models import CatalogoModelo, Dispositivo, Sede


def registrar_dispositivo(db, sede_id, tipo, direccion, puerto=80,
                          usuario=None, password=None, numero_serie=None,
                          nombre=None):
    """Da de alta un dispositivo, o reutiliza el que ya tenga esa serie.

    Si `numero_serie` coincide con una fila existente —incluso una dada de
    baja— se actualiza esa fila y se la reactiva, en vez de crear otra. Es lo
    que mantiene estable `dispositivo_id` y, con él, la unicidad del
    histórico.

    Sin `numero_serie` no hay nada que reutilizar: la serie se conoce al
    hablar con el aparato, no al teclear su IP, así que un alta sin serie
    siempre crea una fila nueva. En cuanto la prueba de conexión averigüe la
    serie, un alta posterior con esa serie sí reutilizará.

    Devuelve `(dispositivo, reutilizado)`.
    """
    # El tipo se valida contra el REGISTRO de adaptadores, no contra el
    # catálogo: el catálogo dice qué se ha evaluado, el registro qué hay
    # implementado. Dar de alta un Suprema sin adaptador crearía una fila que
    # falla en la primera extracción, y el usuario creería que compró algo
    # compatible.
    _validar_tipo(tipo)
    if sede_id is None or db.get(Sede, sede_id) is None:
        raise ValueError(f"No existe la sede {sede_id}")

    existente = None
    if numero_serie:
        existente = (
            db.query(Dispositivo)
            .filter(Dispositivo.numero_serie == numero_serie)
            .first()
        )

    if existente is not None:
        existente.sede_id = sede_id
        existente.tipo = tipo
        existente.direccion = direccion
        existente.puerto = puerto
        existente.usuario = usuario
        if password is not None:
            existente.password = password
        if nombre is not None:
            existente.nombre = nombre
        # Volver a darlo de alta es, explícitamente, volver a activarlo.
        existente.activo = True
        db.commit()
        return existente, True

    d = Dispositivo(
        sede_id=sede_id, tipo=tipo, nombre=nombre, direccion=direccion,
        puerto=puerto, usuario=usuario, numero_serie=numero_serie,
    )
    if password is not None:
        d.password = password
    db.add(d)
    db.commit()
    return d, False


def desactivar_dispositivo(db, dispositivo_id):
    """Da de baja un dispositivo SIN borrarlo.

    Nunca se borra físicamente: `registros_asistencia.dispositivo_id` lo
    referencia, y borrar la fila dejaría el histórico huérfano o haría fallar
    la clave ajena. Un dispositivo inactivo no se consulta en la extracción
    (Tarea 15) pero su histórico sigue completo y atribuido.

    Devuelve el dispositivo, o None si no existe.
    """
    d = db.get(Dispositivo, dispositivo_id)
    if d is None:
        return None
    d.activo = False
    db.commit()
    return d


def dispositivos_activos(db):
    """Los dispositivos que la extracción debe recorrer (Tarea 15)."""
    return (
        db.query(Dispositivo)
        .filter(Dispositivo.activo == True)   # noqa: E712 - SQLAlchemy
        .order_by(Dispositivo.id)
        .all()
    )


# ═══════════════════════════════════════════════════════════════════════════════
#  Serialización: la contraseña NUNCA sale
# ═══════════════════════════════════════════════════════════════════════════════
def a_dict(dispositivo):
    """El dispositivo tal como lo ve la API.

    No lleva `password` ni `password_cifrada`. No es solo por el claro: el
    token cifrado tampoco sale, porque publicarlo lo regala a cualquiera que
    pueda leer la respuesta, y entonces la seguridad pasa a depender solo de
    que nadie se lleve la FERNET_KEY. Es gratis no darlo.

    En su lugar va `tiene_password`, que es lo único que la interfaz necesita
    para decidir si pintar «configurada» o pedirla. El nombre evita incluso
    la palabra `password` como clave, para que una comprobación ingenua del
    estilo «que no haya ninguna clave con password» siga siendo cierta.
    """
    return {
        "id": dispositivo.id,
        "sede_id": dispositivo.sede_id,
        "sede": dispositivo.sede.nombre if dispositivo.sede else None,
        "tipo": dispositivo.tipo,
        "nombre": dispositivo.nombre,
        "direccion": dispositivo.direccion,
        "puerto": dispositivo.puerto,
        "usuario": dispositivo.usuario,
        "tiene_password": bool(dispositivo.password_cifrada),
        "numero_serie": dispositivo.numero_serie,
        "estado_compatibilidad": dispositivo.estado_compatibilidad,
        "activo": dispositivo.activo,
        "ultima_marcacion": (dispositivo.ultima_marcacion.isoformat()
                             if dispositivo.ultima_marcacion else None),
        "ultima_prueba_en": (dispositivo.ultima_prueba_en.isoformat()
                             if dispositivo.ultima_prueba_en else None),
        "ultima_prueba_ok": dispositivo.ultima_prueba_ok,
        "ultima_prueba_mensaje": dispositivo.ultima_prueba_mensaje,
    }


def sede_a_dict(sede):
    return {
        "id": sede.id,
        "nombre": sede.nombre,
        "direccion": sede.direccion,
        "zona_horaria": sede.zona_horaria,
        "dispositivos": len(sede.dispositivos),
    }


# ═══════════════════════════════════════════════════════════════════════════════
#  Sedes
# ═══════════════════════════════════════════════════════════════════════════════
def listar_sedes(db):
    return db.query(Sede).order_by(Sede.nombre).all()


def crear_sede(db, nombre, direccion=None, zona_horaria="America/Bogota"):
    """Da de alta una sede, validando su zona horaria.

    La zona se valida contra la base de zonas del sistema y NO se acepta a
    ciegas. §7.5 la mete en el cálculo del día: una zona mal escrita
    -America/Bogotá con acento, por ejemplo- no haría fallar nada visible,
    pero metería las marcas en el día equivocado en cuanto un aparato dejara
    de informar su desfase.
    """
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValueError("La sede necesita un nombre.")
    _validar_zona(zona_horaria)
    if db.query(Sede).filter(Sede.nombre == nombre).first():
        raise ValueError(f"Ya existe una sede llamada {nombre!r}.")

    s = Sede(nombre=nombre, direccion=direccion,
             zona_horaria=zona_horaria or "America/Bogota")
    db.add(s)
    db.commit()
    return s


def editar_sede(db, sede_id, nombre=None, direccion=None, zona_horaria=None):
    s = db.get(Sede, sede_id)
    if s is None:
        raise ValueError(f"No existe la sede {sede_id}")
    if nombre is not None:
        nombre = nombre.strip()
        if not nombre:
            raise ValueError("La sede necesita un nombre.")
        choque = db.query(Sede).filter(Sede.nombre == nombre,
                                       Sede.id != sede_id).first()
        if choque:
            raise ValueError(f"Ya existe una sede llamada {nombre!r}.")
        s.nombre = nombre
    if direccion is not None:
        s.direccion = direccion
    if zona_horaria is not None:
        _validar_zona(zona_horaria)
        s.zona_horaria = zona_horaria
    db.commit()
    return s


def borrar_sede(db, sede_id):
    """Borra una sede, pero solo si no tiene dispositivos.

    A diferencia de un dispositivo, una sede vacía no está referenciada por
    ningún registro de asistencia, así que se puede borrar de verdad. Con
    dispositivos colgando, no: sus marcas quedarían sin sede y el filtro de
    los informes (Tarea 16) dejaría de funcionar para ellas.
    """
    s = db.get(Sede, sede_id)
    if s is None:
        raise ValueError(f"No existe la sede {sede_id}")
    if s.dispositivos:
        raise ValueError(
            f"La sede {s.nombre!r} tiene {len(s.dispositivos)} dispositivo(s). "
            f"Movelos a otra sede antes de borrarla."
        )
    db.delete(s)
    db.commit()


def _validar_zona(zona_horaria):
    if not zona_horaria:
        return
    if zona_horaria not in available_timezones():
        raise ValueError(
            f"La zona horaria {zona_horaria!r} no existe. Usá un nombre IANA, "
            f"como America/Bogota."
        )
    # Construirla además atrapa los casos que el listado da por válidos pero
    # el sistema no puede cargar.
    ZoneInfo(zona_horaria)


# ═══════════════════════════════════════════════════════════════════════════════
#  Tipos de biométrico que el producto ofrece
# ═══════════════════════════════════════════════════════════════════════════════
def tipos_biometrico(db):
    """Qué puede elegir un administrador al dar de alta un aparato.

    Cruza tres cosas:
      - el CATÁLOGO (`CatalogoModelo`): qué declara soportar el producto y con
        qué respaldo;
      - el REGISTRO de adaptadores: qué hay implementado de verdad;
      - las CAPACIDADES de cada adaptador, para que la interfaz dibuje solo
        lo que el aparato sabe hacer (Tarea 14).

    `implementado` es la columna que impide el anti-objetivo más caro del
    diseño. El catálogo incluye Suprema y Anviz porque están evaluadas, pero
    no hay adaptador: ofrecerlas como seleccionables sería prometer una
    compatibilidad que no existe.
    """
    implementados = set(tipos_registrados())
    salida = []
    for fila in db.query(CatalogoModelo).order_by(CatalogoModelo.marca,
                                                  CatalogoModelo.tipo).all():
        implementado = fila.tipo in implementados
        salida.append({
            "tipo": fila.tipo,
            "marca": fila.marca,
            "modelo": fila.modelo,
            "firmware": fila.firmware,
            "estado_compatibilidad": fila.estado,
            "notas": fila.notas,
            "implementado": implementado,
            "capacidades": (capacidades_de(fila.tipo).a_dict()
                            if implementado else None),
        })
    return salida


def _validar_tipo(tipo):
    disponibles = tipos_registrados()
    if tipo not in disponibles:
        raise ValueError(
            f"No hay adaptador para el tipo {tipo!r}. Implementados: "
            f"{', '.join(disponibles) or 'ninguno'}."
        )


# ═══════════════════════════════════════════════════════════════════════════════
#  Dispositivos: edición
# ═══════════════════════════════════════════════════════════════════════════════
def editar_dispositivo(db, dispositivo_id, **campos):
    """Actualiza un dispositivo.

    `password` solo se toca si viene en `campos`: la interfaz no reenvía la
    contraseña al editar la dirección, igual que ya ocurre con la
    configuración de correo. Pasarla como None explícito la borra; no pasarla
    la conserva.
    """
    d = db.get(Dispositivo, dispositivo_id)
    if d is None:
        raise ValueError(f"No existe el dispositivo {dispositivo_id}")

    if campos.get("sede_id") is not None:
        if db.get(Sede, campos["sede_id"]) is None:
            raise ValueError(f"No existe la sede {campos['sede_id']}")

    if campos.get("tipo") is not None:
        _validar_tipo(campos["tipo"])

    if campos.get("numero_serie"):
        choque = db.query(Dispositivo).filter(
            Dispositivo.numero_serie == campos["numero_serie"],
            Dispositivo.id != dispositivo_id,
        ).first()
        if choque:
            raise ValueError(
                f"El número de serie {campos['numero_serie']!r} ya es del "
                f"dispositivo {choque.id}. La serie identifica al aparato y "
                f"ancla la unicidad de su histórico."
            )

    for campo in ("sede_id", "tipo", "nombre", "direccion", "puerto",
                  "usuario", "numero_serie", "activo"):
        if campo in campos and campos[campo] is not None:
            setattr(d, campo, campos[campo])

    if "password" in campos:
        d.password = campos["password"]

    db.commit()
    return d
