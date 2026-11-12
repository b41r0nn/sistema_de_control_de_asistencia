"""
backend/identidad_service.py
Resolución de identidad: de un código leído en un aparato a la persona.

Tarea 7 del plan 2026-11-10-plataforma-multibiometrico. Es el cambio más
delicado del hito.

QUÉ SUSTITUYE
Hoy la identidad se resuelve por igualdad de cadenas entre
`RegistroAsistencia.empleado_id` —que, pese al nombre, guarda el CÓDIGO que
reportó el aparato— y `Empleado.employee_id`. Es un `primaryjoin` sin clave
ajena, y de él dependen `generar_reporte` y `calcular_tardanzas_dia`.

Con un solo aparato eso funciona. Con dos se rompe en silencio: el 1001 del
aparato A y el 1001 del aparato B serían la misma persona sin que nada
fallara, y las marcas de una se sumarían a la nómina de la otra. Por eso la
resolución pasa a ser una búsqueda de DOS columnas:
`(dispositivo_id, codigo_en_equipo)`.

QUÉ PASA CON UN CÓDIGO DESCONOCIDO
Nunca se descarta la marcación. Se queda guardada sin empleado asociado y
aparece en «Marcas sin Empleado Asociado», donde un administrador la asocia a
mano (§8.3). La fusión es siempre un acto humano explícito: aquí no se
adivina por nombre ni por parecido.
"""
from .models import Empleado, EmpleadoCredencial

# Centinela interno: ese código existe en más de un aparato y, sin saber de
# cuál vino la marca, no se puede decidir a quién pertenece.
_AMBIGUO = object()


def resolver_empleado(db, dispositivo_id, codigo):
    """La persona dueña de `codigo` en `dispositivo_id`, o None.

    None no significa error: significa que ese código no tiene credencial
    conocida. La marcación se guarda igual y queda para reconciliar a mano.
    """
    if not codigo:
        return None

    if dispositivo_id is not None:
        cred = (
            db.query(EmpleadoCredencial)
            .filter(EmpleadoCredencial.dispositivo_id == dispositivo_id,
                    EmpleadoCredencial.codigo_en_equipo == codigo)
            .first()
        )
        return cred.empleado if cred else None

    return _resolver_sin_dispositivo(db, codigo)


def _resolver_sin_dispositivo(db, codigo):
    """Respaldo TRANSITORIO para las marcas que no dicen de qué aparato vienen.

    POR QUÉ EXISTE
    `RegistroAsistencia.dispositivo_id` es nullable hasta la Tarea 15, porque
    el camino de escritura de hoy —`extractor_hikvision.save_to_db`— todavía
    no sabe de dispositivos. Sin este respaldo, cada extracción hecha entre
    esta tarea y la 15 produciría marcas irresolubles y las personas
    desaparecerían de los informes sin que nada fallara. Eso es justo el tipo
    de fallo silencioso que el diseño prohíbe.

    POR QUÉ NO ADIVINA
    Solo resuelve si el código es inequívoco: si existe en un único aparato.
    Si aparece en dos, devuelve None y la marca va a reconciliación humana.
    Elegir uno sería inventar el dato que falta, y el coste de equivocarse es
    una nómina mal calculada.

    RETIRAR cuando se retire el camino viejo `extractor_hikvision.save_to_db`
    y `dispositivo_id` pase a NOT NULL. No fue en la Tarea 15 como se preveía:
    el camino nuevo (extraccion_service) nunca escribe nulo, pero mientras
    save_to_db exista -protegido por la caracterización- sigue habiendo un
    camino que sí puede, así que el respaldo todavía hace falta.
    """
    creds = (
        db.query(EmpleadoCredencial)
        .filter(EmpleadoCredencial.codigo_en_equipo == codigo)
        .limit(2)
        .all()
    )
    if len(creds) != 1:
        return None
    return creds[0].empleado


def mapa_credenciales(db):
    """Todas las credenciales de una vez, para resolver lotes sin N+1.

    `generar_reporte` y `calcular_tardanzas_dia` recorren miles de registros;
    una consulta por marca convertiría cada informe en un problema de
    rendimiento. Devuelve un objeto con el mismo criterio que
    `resolver_empleado`, incluido el respaldo transitorio.
    """
    creds = (
        db.query(EmpleadoCredencial)
        .join(Empleado, Empleado.id == EmpleadoCredencial.empleado_id)
        .all()
    )
    return MapaIdentidad(creds)


class MapaIdentidad:
    """Resolución en memoria, con el mismo criterio que `resolver_empleado`."""

    def __init__(self, credenciales):
        self._por_par = {}
        por_codigo = {}
        for c in credenciales:
            self._por_par[(c.dispositivo_id, c.codigo_en_equipo)] = c.empleado
            # Si un código aparece en dos aparatos deja de ser utilizable como
            # respaldo: se marca ambiguo en vez de quedarse con el último,
            # que sería elegir al azar.
            if c.codigo_en_equipo in por_codigo:
                por_codigo[c.codigo_en_equipo] = _AMBIGUO
            else:
                por_codigo[c.codigo_en_equipo] = c.empleado
        self._por_codigo = por_codigo

    def resolver(self, dispositivo_id, codigo):
        """La persona, o None si el código no tiene credencial conocida."""
        if not codigo:
            return None
        if dispositivo_id is not None:
            return self._por_par.get((dispositivo_id, codigo))
        # Respaldo transitorio, ver `_resolver_sin_dispositivo`.
        emp = self._por_codigo.get(codigo)
        return None if emp is _AMBIGUO else emp

    def codigos_de(self, empleados):
        """Los códigos de un conjunto de empleados.

        Sirve para estrechar la consulta de registros antes de resolver en
        memoria: traer el período completo de una empresa grande para
        descartarlo después sería gratuito en corrección y caro en memoria.
        """
        ids = {e.id for e in empleados}
        return {codigo for (_, codigo), emp in self._por_par.items()
                if emp.id in ids}

    def __len__(self):
        return len(self._por_par)
