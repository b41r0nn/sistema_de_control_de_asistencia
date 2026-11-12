"""
tests/test_identidad.py
Identidad del empleado por credencial de dispositivo. Fase 1b del plan
2026-11-10-plataforma-multibiometrico (Tareas 6 a 9).

LA FASE QUE SÍ TOCA EL NÚCLEO
Hoy la identidad se resuelve por igualdad de cadenas entre
`RegistroAsistencia.empleado_id` y `Empleado.employee_id`, con un
`primaryjoin` sin clave ajena, y de eso dependen `generar_reporte` y
`calcular_tardanzas_dia`. Pasar a credenciales por dispositivo convierte esa
resolución en una búsqueda de dos columnas.

Lo que esta fase tiene que conseguir, en una frase: **una persona es UN
empleado aunque marque en varios aparatos**. Lo contrario convertiría a quien
marca en dos sedes en dos empleados distintos.
"""
import pytest
from alembic import command
from sqlalchemy.exc import IntegrityError

from backend.models import (
    Sede, Dispositivo, Empleado, EmpleadoCredencial, RegistroAsistencia,
)
from tests.ayuda_migraciones import config as _config, crear_base_vieja, filas, uno


# ── Fixtures de modelo ───────────────────────────────────────────────────────

@pytest.fixture
def sede(db):
    s = Sede(nombre="Principal")
    db.add(s)
    db.commit()
    return s


@pytest.fixture
def dos_dispositivos(db, sede):
    """Dos lectores: el escenario que la Fase 1b existe para soportar."""
    a = Dispositivo(sede_id=sede.id, tipo="hikvision", direccion="10.0.0.1",
                    numero_serie="SN-A")
    b = Dispositivo(sede_id=sede.id, tipo="hikvision", direccion="10.0.0.2",
                    numero_serie="SN-B")
    db.add_all([a, b])
    db.commit()
    return a, b


# ── El modelo de credencial ──────────────────────────────────────────────────

def test_mismo_codigo_en_dos_dispositivos_son_credenciales_distintas(db, dos_dispositivos):
    """El identificador del equipo NO es global: el 1001 del aparato A y el
    1001 del aparato B pueden ser dos personas distintas. Es exactamente el
    fallo silencioso que el diseño describe —«dos empleados con el mismo
    identificador en equipos distintos se mezclarían sin aviso»— y por eso la
    unicidad es por `(dispositivo_id, codigo_en_equipo)` y no por el código."""
    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    luis = Empleado(nombre="Gómez, Luis")
    db.add_all([ana, luis])
    db.commit()

    db.add(EmpleadoCredencial(empleado_id=ana.id, dispositivo_id=a.id,
                              codigo_en_equipo="1001"))
    db.add(EmpleadoCredencial(empleado_id=luis.id, dispositivo_id=b.id,
                              codigo_en_equipo="1001"))
    db.commit()

    assert db.query(EmpleadoCredencial).count() == 2


def test_un_codigo_no_se_puede_repetir_en_el_mismo_dispositivo(db, dos_dispositivos):
    """Dentro de un aparato el código sí identifica a una sola persona. Dos
    credenciales iguales harían ambiguo a quién pertenece cada marca."""
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    luis = Empleado(nombre="Gómez, Luis")
    db.add_all([ana, luis])
    db.commit()

    db.add(EmpleadoCredencial(empleado_id=ana.id, dispositivo_id=a.id,
                              codigo_en_equipo="1001"))
    db.commit()

    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(EmpleadoCredencial(empleado_id=luis.id, dispositivo_id=a.id,
                                      codigo_en_equipo="1001"))


def test_una_persona_puede_tener_credencial_en_varios_dispositivos(db, dos_dispositivos):
    """El caso que justifica toda la fase: quien marca en dos sedes es una
    sola persona con dos credenciales, no dos empleados."""
    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()

    db.add(EmpleadoCredencial(empleado_id=ana.id, dispositivo_id=a.id,
                              codigo_en_equipo="1001"))
    db.add(EmpleadoCredencial(empleado_id=ana.id, dispositivo_id=b.id,
                              codigo_en_equipo="7777"))
    db.commit()

    db.refresh(ana)
    assert {c.codigo_en_equipo for c in ana.credenciales} == {"1001", "7777"}
    assert db.query(Empleado).count() == 1


def test_borrar_un_empleado_se_lleva_sus_credenciales(db, dos_dispositivos):
    """Una credencial sin empleado no significa nada: es basura que haría
    fallar la resolución de identidad con un empleado inexistente."""
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()
    db.add(EmpleadoCredencial(empleado_id=ana.id, dispositivo_id=a.id,
                              codigo_en_equipo="1001"))
    db.commit()

    db.delete(ana)
    db.commit()

    assert db.query(EmpleadoCredencial).count() == 0


def test_la_credencial_conoce_su_empleado_y_su_dispositivo(db, dos_dispositivos):
    """Las dos relaciones las usa la resolución de identidad de la Tarea 7."""
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()
    c = EmpleadoCredencial(empleado_id=ana.id, dispositivo_id=a.id,
                           codigo_en_equipo="1001")
    db.add(c)
    db.commit()

    assert c.empleado.nombre == "Pérez, Ana"
    assert c.dispositivo.numero_serie == "SN-A"


# ── La migración de identidad ────────────────────────────────────────────────

EMPLEADOS_PREVIOS = [
    ("1001", "Pérez, Ana"),
    ("1002", "Gómez, Luis"),
    ("1003", "Díaz, Carla"),
]

REGISTROS_PREVIOS = [
    ("1001", "Pérez, Ana",  "2026-10-13", "07:52:10", "Fingerprint Recognition Passed"),
    ("1002", "Gómez, Luis", "2026-10-13", "07:58:41", "Face Authentication Passed"),
]


@pytest.fixture
def base_con_empleados(tmp_path, monkeypatch):
    """La foto de REDIHOS antes de la Fase 1b: empleados con su código en
    `employee_id`, y registros que se resuelven por igualdad de cadenas."""
    url = crear_base_vieja(tmp_path / "identidad.db", monkeypatch,
                           registros=REGISTROS_PREVIOS,
                           empleados=EMPLEADOS_PREVIOS)
    return url, _config(url)


def test_migracion_crea_una_credencial_por_empleado(base_con_empleados):
    """Criterio de aceptación: cada empleado existente conserva su código,
    ahora como credencial contra el dispositivo heredado. Si la migración
    perdiera una, las marcas de esa persona dejarían de resolverse y
    desaparecería de los informes sin que nada fallara."""
    url, cfg = base_con_empleados

    command.upgrade(cfg, "head")

    assert uno(url, "SELECT COUNT(*) FROM empleado_credenciales") == len(EMPLEADOS_PREVIOS)
    for codigo, nombre in EMPLEADOS_PREVIOS:
        fila = filas(url,
                     "SELECT c.codigo_en_equipo, e.nombre FROM empleado_credenciales c "
                     "JOIN empleados e ON e.id = c.empleado_id "
                     "WHERE c.codigo_en_equipo = :c", c=codigo)
        assert len(fila) == 1
        assert fila[0]["nombre"] == nombre


def test_las_credenciales_migradas_apuntan_al_dispositivo_heredado(base_con_empleados):
    """Antes de migrar había un solo aparato: todas las credenciales son
    suyas. Dejarlas sin dispositivo las haría irresolubles."""
    url, cfg = base_con_empleados

    command.upgrade(cfg, "head")

    disp_id = uno(url, "SELECT id FROM dispositivos")
    assert disp_id is not None
    assert uno(url, "SELECT COUNT(*) FROM empleado_credenciales "
                    "WHERE dispositivo_id = :d", d=disp_id) == len(EMPLEADOS_PREVIOS)


def test_la_migracion_no_toca_a_los_empleados(base_con_empleados):
    """`employee_id` NO se borra en esta migración. Mientras el núcleo siga
    usándolo —hasta la Tarea 7— quitarlo dejaría el sistema sin identidad.
    Se retira cuando nadie lo lea."""
    url, cfg = base_con_empleados
    antes = filas(url, "SELECT employee_id, nombre FROM empleados ORDER BY id")

    command.upgrade(cfg, "head")

    assert [dict(f) for f in filas(url, "SELECT employee_id, nombre FROM empleados ORDER BY id")] \
        == [dict(f) for f in antes]


def test_un_empleado_sin_codigo_no_genera_credencial(tmp_path, monkeypatch):
    """`employee_id` admite nulo: hay empleados dados de alta a mano que
    nunca marcaron. Inventarles una credencial con código nulo crearía una
    fila que no resuelve nada y que choca con la unicidad."""
    url = crear_base_vieja(tmp_path / "sin_codigo.db", monkeypatch,
                           registros=REGISTROS_PREVIOS,
                           empleados=[("1001", "Pérez, Ana"), (None, "Sin Marcar, Juan")])

    command.upgrade(_config(url), "head")

    assert uno(url, "SELECT COUNT(*) FROM empleado_credenciales") == 1
    assert uno(url, "SELECT COUNT(*) FROM empleado_credenciales "
                    "WHERE codigo_en_equipo IS NULL") == 0


def test_una_base_sin_dispositivo_no_crea_credenciales(tmp_path, monkeypatch):
    """Instalación nueva: hay empleados pero ningún aparato del que heredar
    credenciales, porque no hay histórico. Las credenciales se crearán al dar
    de alta el dispositivo y sincronizar (Tarea 9)."""
    url = crear_base_vieja(tmp_path / "nueva.db", monkeypatch,
                           empleados=EMPLEADOS_PREVIOS)   # sin registros

    command.upgrade(_config(url), "head")

    assert uno(url, "SELECT COUNT(*) FROM dispositivos") == 0
    assert uno(url, "SELECT COUNT(*) FROM empleado_credenciales") == 0


def test_el_downgrade_conserva_empleados_y_registros(base_con_empleados):
    """La vuelta atrás pierde las credenciales, que es inevitable, pero
    `employee_id` sigue ahí y el sistema vuelve a resolver por cadenas."""
    url, cfg = base_con_empleados
    command.upgrade(cfg, "head")

    # Revisión explícita y no "-1": `c3d4e5f6a7b8` es la anterior a la que
    # crea `empleado_credenciales`. Un "-1" apuntaría a otra en cuanto se
    # añada una migración nueva.
    command.downgrade(cfg, "c3d4e5f6a7b8")

    assert uno(url, "SELECT COUNT(*) FROM empleados") == len(EMPLEADOS_PREVIOS)
    assert uno(url, "SELECT COUNT(*) FROM registros_asistencia") == len(REGISTROS_PREVIOS)
    tablas = {f["name"] for f in filas(url, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "empleado_credenciales" not in tablas


# ═════════════════════════════════════════════════════════════════════════════
# Tarea 7: la resolución en el núcleo
#
# El cambio más delicado del hito. Lo que se comprueba aquí es que una persona
# sea UNA persona aunque marque en varios aparatos, y que un código que nadie
# reconoce no haga desaparecer la marca.
# ═════════════════════════════════════════════════════════════════════════════

from datetime import date, time

from backend.identidad_service import mapa_credenciales, resolver_empleado


def _credencial(db, empleado, dispositivo, codigo):
    c = EmpleadoCredencial(empleado_id=empleado.id, dispositivo_id=dispositivo.id,
                           codigo_en_equipo=codigo)
    db.add(c)
    db.commit()
    return c


def _marca(db, dispositivo, codigo, nombre, dia, hora):
    r = RegistroAsistencia(
        # `empleado_id` guarda el CÓDIGO del aparato, pese al nombre.
        empleado_id=codigo,
        dispositivo_id=dispositivo.id if dispositivo else None,
        nombre_empleado=nombre,
        fecha=dia,
        hora=hora,
        tipo_evento="Fingerprint Recognition Passed",
        evento_raw=f"{dia}T{hora}-05:00",
    )
    db.add(r)
    db.commit()
    return r


# ── resolver_empleado ────────────────────────────────────────────────────────

def test_resolver_empleado_encuentra_a_la_persona_de_ese_aparato(db, dos_dispositivos):
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()
    _credencial(db, ana, a, "1001")

    assert resolver_empleado(db, a.id, "1001").id == ana.id


def test_el_mismo_codigo_en_dos_aparatos_resuelve_a_personas_distintas(db, dos_dispositivos):
    """El fallo que esta tarea existe para impedir. Antes, con la resolución
    por igualdad de cadenas, estas dos marcas habrían caído en la misma
    persona y las horas de una se habrían sumado a la nómina de la otra."""
    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    luis = Empleado(nombre="Gómez, Luis")
    db.add_all([ana, luis])
    db.commit()
    _credencial(db, ana, a, "1001")
    _credencial(db, luis, b, "1001")

    assert resolver_empleado(db, a.id, "1001").nombre == "Pérez, Ana"
    assert resolver_empleado(db, b.id, "1001").nombre == "Gómez, Luis"


def test_codigo_desconocido_no_resuelve_pero_la_marca_sigue_ahi(db, dos_dispositivos):
    """*Cubre el Review Focus 2.*

    Un código sin credencial conocida devuelve None, y eso NO es un error: la
    marcación se guarda igual, sin empleado asociado, y queda para que un
    administrador la asocie a mano (§8.3). Descartarla sería perder una marca
    real de una persona real."""
    a, _ = dos_dispositivos

    _marca(db, a, "9999", "Desconocido", date(2026, 10, 13), time(8, 0))

    assert resolver_empleado(db, a.id, "9999") is None
    # Acotado a ESTE dispositivo: la suite heredada fuga filas entre módulos
    # (está documentado en tests/test_caracterizacion_hikvision.py), así que
    # contar toda la tabla haría la prueba dependiente del orden.
    del_aparato = db.query(RegistroAsistencia).filter_by(dispositivo_id=a.id).all()
    assert len(del_aparato) == 1
    assert del_aparato[0].empleado_id == "9999"
    assert resolver_empleado(db, a.id, del_aparato[0].empleado_id) is None


def test_resolver_sin_codigo_devuelve_none(db, dos_dispositivos):
    """Una marca sin código —las hay: autenticaciones que no reportan
    `employeeNoString`— no resuelve a nadie y no debe reventar."""
    a, _ = dos_dispositivos
    assert resolver_empleado(db, a.id, None) is None
    assert resolver_empleado(db, a.id, "") is None


# ── El respaldo transitorio para marcas sin dispositivo ──────────────────────

def test_una_marca_sin_dispositivo_resuelve_si_el_codigo_es_inequivoco(db, dos_dispositivos):
    """Respaldo TRANSITORIO, documentado en `identidad_service`.

    `RegistroAsistencia.dispositivo_id` es nullable hasta la Tarea 15, porque
    `save_to_db` todavía no sabe de dispositivos. Sin este respaldo, cada
    extracción hecha entre esta tarea y la 15 produciría marcas irresolubles
    y las personas desaparecerían de los informes sin que nada fallara."""
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()
    _credencial(db, ana, a, "1001")

    assert resolver_empleado(db, None, "1001").id == ana.id


def test_una_marca_sin_dispositivo_no_resuelve_si_el_codigo_es_ambiguo(db, dos_dispositivos):
    """Y aquí está el límite del respaldo: si el código existe en dos
    aparatos, elegir uno sería inventar el dato que falta. Devuelve None y la
    marca va a reconciliación humana. El coste de equivocarse es una nómina
    mal calculada; el de no adivinar, una fila que alguien revisa."""
    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    luis = Empleado(nombre="Gómez, Luis")
    db.add_all([ana, luis])
    db.commit()
    _credencial(db, ana, a, "1001")
    _credencial(db, luis, b, "1001")

    assert resolver_empleado(db, None, "1001") is None


def test_el_mapa_en_memoria_resuelve_igual_que_la_consulta(db, dos_dispositivos):
    """`generar_reporte` recorre miles de marcas y no puede hacer una consulta
    por cada una. El mapa tiene que decidir EXACTAMENTE lo mismo que la
    consulta, respaldo transitorio incluido: si divergieran, un informe y el
    panel dirían cosas distintas sobre la misma marca."""
    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    luis = Empleado(nombre="Gómez, Luis")
    db.add_all([ana, luis])
    db.commit()
    _credencial(db, ana, a, "1001")
    _credencial(db, luis, b, "1001")
    _credencial(db, ana, b, "7777")

    mapa = mapa_credenciales(db)
    casos = [(a.id, "1001"), (b.id, "1001"), (b.id, "7777"),
             (a.id, "9999"), (None, "1001"), (None, "7777"), (None, None)]
    for disp_id, codigo in casos:
        por_consulta = resolver_empleado(db, disp_id, codigo)
        por_mapa = mapa.resolver(disp_id, codigo)
        esperado = por_consulta.id if por_consulta else None
        obtenido = por_mapa.id if por_mapa else None
        assert esperado == obtenido, f"divergen en {(disp_id, codigo)}"


# ── El núcleo: tardanzas ─────────────────────────────────────────────────────

def test_una_persona_con_dos_credenciales_tiene_una_sola_tardanza(db, turno_muestra,
                                                                  dos_dispositivos):
    """Marca en el aparato A a las 8:15 y en el B a las 8:40, el mismo día.

    Es UNA persona que llegó a las 8:15, no dos empleados con dos tardanzas.
    Antes de esta tarea, agrupar por código habría producido dos filas y
    habría contado la tardanza dos veces."""
    from backend.report_service import calcular_tardanzas_dia

    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana", turno_id=turno_muestra.id, activo=True)
    db.add(ana)
    db.commit()
    _credencial(db, ana, a, "1001")
    _credencial(db, ana, b, "7777")

    lunes = date(2026, 10, 13)
    _marca(db, a, "1001", "Pérez, Ana", lunes, time(8, 15))
    _marca(db, b, "7777", "Pérez, Ana", lunes, time(8, 40))

    tardanzas = calcular_tardanzas_dia(db, lunes)

    assert len(tardanzas) == 1
    assert tardanzas[0]["nombre"] == "Pérez, Ana"
    # La primera marca del día es la más temprana de las DOS, no la del
    # primer aparato que se consultó.
    assert tardanzas[0]["primera_marca"] == "08:15"
    assert tardanzas[0]["tardanza_mins"] == 5


def test_dos_personas_con_el_mismo_codigo_producen_dos_tardanzas(db, turno_muestra,
                                                                 dos_dispositivos):
    """El simétrico del anterior, y el fallo silencioso que se corrige: dos
    personas distintas que comparten el código 1001 en aparatos distintos son
    dos tardanzas, no una."""
    from backend.report_service import calcular_tardanzas_dia

    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana", turno_id=turno_muestra.id, activo=True)
    luis = Empleado(nombre="Gómez, Luis", turno_id=turno_muestra.id, activo=True)
    db.add_all([ana, luis])
    db.commit()
    _credencial(db, ana, a, "1001")
    _credencial(db, luis, b, "1001")

    lunes = date(2026, 10, 13)
    _marca(db, a, "1001", "Pérez, Ana", lunes, time(8, 15))
    _marca(db, b, "1001", "Gómez, Luis", lunes, time(8, 30))

    tardanzas = calcular_tardanzas_dia(db, lunes)

    assert {t["nombre"] for t in tardanzas} == {"Pérez, Ana", "Gómez, Luis"}
    assert {t["tardanza_mins"] for t in tardanzas} == {5, 20}


def test_una_marca_sin_credencial_no_cuenta_como_tardanza(db, turno_muestra,
                                                          dos_dispositivos):
    """Conducta que se conserva: una marca de alguien no asociado no entra en
    el cálculo. Lo que cambia es el criterio de «no asociado», que pasa de
    «su nombre no está en empleados» a «su código no tiene credencial»."""
    from backend.report_service import calcular_tardanzas_dia

    a, _ = dos_dispositivos
    lunes = date(2026, 10, 13)
    _marca(db, a, "9999", "Desconocido", lunes, time(9, 30))

    assert calcular_tardanzas_dia(db, lunes) == []


# ── El núcleo: el informe Excel ──────────────────────────────────────────────

def _nombres_en_el_excel(contenido, nombre):
    """Cuántas celdas del informe contienen ese nombre exacto."""
    import io
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(contenido))
    ws = wb.active
    return sum(1 for fila in ws.iter_rows() for c in fila if c.value == nombre)


def test_una_persona_con_dos_credenciales_es_un_solo_empleado_en_el_informe(
        db, turno_muestra, dos_dispositivos):
    """Criterio de aceptación de la Fase 1b, comprobado sobre el Excel de
    verdad y no sobre una estructura intermedia: «una persona con credenciales
    en dos dispositivos produce UN SOLO empleado en los informes»."""
    from backend.report_service import generar_reporte

    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana", turno_id=turno_muestra.id, activo=True)
    db.add(ana)
    db.commit()
    _credencial(db, ana, a, "1001")
    _credencial(db, ana, b, "7777")

    lunes = date(2026, 10, 13)
    _marca(db, a, "1001", "Pérez, Ana", lunes, time(8, 15))
    _marca(db, b, "7777", "Ana P.", lunes, time(17, 2))   # el aparato B la llama distinto

    contenido = generar_reporte(db, lunes, lunes)

    # Una sola fila para la persona, con el nombre CANÓNICO de `Empleado`.
    assert _nombres_en_el_excel(contenido, "Pérez, Ana") == 1
    # Y nunca el nombre que informó el aparato: la identidad no la pone el
    # equipo, la pone la credencial.
    assert _nombres_en_el_excel(contenido, "Ana P.") == 0


def test_el_informe_ignora_las_marcas_de_codigos_desconocidos(db, turno_muestra,
                                                              dos_dispositivos):
    """Una marca sin credencial no aparece en el informe, pero tampoco lo
    rompe: sigue en la base para reconciliarse."""
    from backend.report_service import generar_reporte

    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana", turno_id=turno_muestra.id, activo=True)
    db.add(ana)
    db.commit()
    _credencial(db, ana, a, "1001")

    lunes = date(2026, 10, 13)
    _marca(db, a, "1001", "Pérez, Ana", lunes, time(8, 15))
    _marca(db, a, "9999", "Intruso", lunes, time(8, 20))

    contenido = generar_reporte(db, lunes, lunes)

    assert _nombres_en_el_excel(contenido, "Pérez, Ana") == 1
    assert _nombres_en_el_excel(contenido, "Intruso") == 0
    assert db.query(RegistroAsistencia).filter_by(empleado_id="9999").count() == 1


# ═════════════════════════════════════════════════════════════════════════════
# Tarea 8: unicidad anclada al número de serie
#
# Una restricción de unicidad no puede abarcar dos tablas, y `numero_serie`
# vive en `dispositivos`. El anclaje se consigue haciendo que
# `dispositivo_id` sea ESTABLE: reutilizar la fila por serie y no borrar
# nunca físicamente.
# ═════════════════════════════════════════════════════════════════════════════

from backend.dispositivo_service import (
    desactivar_dispositivo, dispositivos_activos, registrar_dispositivo,
)


def test_dar_de_alta_una_serie_ya_conocida_reutiliza_la_fila(db, sede):
    """La regla que sostiene todo lo demás. Si al recrear un dispositivo
    naciera una fila nueva, la siguiente extracción bajaría otra vez su
    histórico con otro `dispositivo_id` y la restricción no lo reconocería
    como duplicado: marcas dobles en los informes y en la nómina."""
    primero, reutilizado = registrar_dispositivo(
        db, sede.id, "hikvision", "10.0.0.1", numero_serie="SN-001")
    assert reutilizado is False

    segundo, reutilizado = registrar_dispositivo(
        db, sede.id, "hikvision", "10.0.0.9", numero_serie="SN-001")

    assert reutilizado is True
    assert segundo.id == primero.id
    assert segundo.direccion == "10.0.0.9"      # se actualiza lo que cambió
    assert db.query(Dispositivo).filter_by(numero_serie="SN-001").count() == 1


def test_volver_a_dar_de_alta_un_dispositivo_dado_de_baja_lo_reactiva(db, sede):
    """Dar de baja y volver a dar de alta es el camino por el que un
    administrador «recrea» un aparato. Tiene que devolver la MISMA fila,
    activa."""
    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 numero_serie="SN-001")
    desactivar_dispositivo(db, d.id)
    assert d.activo is False

    otra_vez, reutilizado = registrar_dispositivo(
        db, sede.id, "hikvision", "10.0.0.1", numero_serie="SN-001")

    assert reutilizado is True
    assert otra_vez.id == d.id
    assert otra_vez.activo is True


def test_un_alta_sin_serie_siempre_crea_fila_nueva(db, sede):
    """La serie se conoce al hablar con el aparato, no al teclear su IP. Dos
    altas sin serie son dos aparatos distintos todavía sin identificar;
    fusionarlos por IP o por nombre sería adivinar."""
    a, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1")
    b, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.2")

    assert a.id != b.id


def test_la_baja_es_logica_y_conserva_el_historico(db, sede):
    """*Cubre el Review Focus 3, mitad del borrado.*

    Nunca se borra físicamente: los registros referencian el dispositivo.
    Borrar la fila dejaría el histórico huérfano o haría fallar la clave
    ajena."""
    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 numero_serie="SN-001")
    _marca(db, d, "1001", "Pérez, Ana", date(2026, 10, 13), time(8, 15))

    desactivar_dispositivo(db, d.id)

    assert db.get(Dispositivo, d.id) is not None
    assert db.get(Dispositivo, d.id).activo is False
    assert db.query(RegistroAsistencia).filter_by(dispositivo_id=d.id).count() == 1


def test_la_extraccion_solo_recorre_los_dispositivos_activos(db, sede):
    """Lo que consume la orquestación de la Tarea 15: un aparato dado de baja
    no se consulta, pero su histórico sigue atribuido."""
    activo, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                      numero_serie="SN-A")
    inactivo, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.2",
                                        numero_serie="SN-B")
    desactivar_dispositivo(db, inactivo.id)

    assert [d.id for d in dispositivos_activos(db)] == [activo.id]


def test_reutilizar_la_fila_conserva_la_password_si_no_se_envia(db, sede):
    """Editar la dirección de un aparato no puede borrarle la contraseña: el
    administrador no la reescribe cada vez, igual que ya ocurre con la
    configuración de correo."""
    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 usuario="admin", password="secreta123",
                                 numero_serie="SN-001")

    registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.9",
                          usuario="admin", numero_serie="SN-001")

    assert d.password == "secreta123"


def test_borrar_y_recrear_dispositivo_no_duplica_historico(db, sede):
    """*Cubre el Review Focus 3.*

    El criterio de aceptación de la Tarea 8, de punta a punta: extraer, dar
    de baja el dispositivo, recrearlo con la MISMA serie y reextraer el mismo
    día no puede duplicar nada.

    La deduplicación de `save_to_db` busca por (código, fecha, hora), así que
    lo que hace que funcione es que `dispositivo_id` siga siendo el mismo. Si
    la recreación hubiera generado una fila nueva, estas marcas serían de
    «otro» aparato y entrarían por segunda vez."""
    from extractor_hikvision import save_to_db

    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 numero_serie="SN-001")
    lote = [{
        "Card Holder": "Pérez, Ana", "Employee ID": "1001",
        "Event Date": date(2026, 10, 13), "Event Time": time(8, 15),
        "Event Type": "Fingerprint Recognition Passed",
        "Raw Time": "2026-10-13T08:15:00-05:00",
    }]
    assert save_to_db(db, lote) == 1
    n_original = db.query(RegistroAsistencia).count()

    desactivar_dispositivo(db, d.id)
    recreado, reutilizado = registrar_dispositivo(
        db, sede.id, "hikvision", "10.0.0.1", numero_serie="SN-001")
    assert reutilizado is True
    assert recreado.id == d.id

    # Reextraer el mismo día: no debe entrar ninguna marca nueva.
    assert save_to_db(db, lote) == 0
    assert db.query(RegistroAsistencia).count() == n_original


# ── La migración de la restricción ───────────────────────────────────────────

def test_la_migracion_cambia_la_restriccion_de_unicidad(base_con_empleados):
    """La restricción pasa a incluir el dispositivo. La vieja impediría
    guardar la marca legítima de una segunda persona que comparte código en
    otro aparato: descartaría asistencia real por una colisión ajena."""
    from sqlalchemy import create_engine, inspect

    url, cfg = base_con_empleados
    eng = create_engine(url)
    try:
        previas = {c["name"] for c in inspect(eng).get_unique_constraints("registros_asistencia")}
        assert "uq_registro_empleado_fecha_hora" in previas
    finally:
        eng.dispose()

    command.upgrade(cfg, "head")

    eng = create_engine(url)
    try:
        insp = inspect(eng)
        actuales = {c["name"]: c["column_names"]
                    for c in insp.get_unique_constraints("registros_asistencia")}
    finally:
        eng.dispose()

    assert "uq_registro_empleado_fecha_hora" not in actuales
    assert set(actuales["uq_registro_dispositivo_empleado_fecha_hora"]) == {
        "dispositivo_id", "empleado_id", "fecha", "hora"}


def test_la_migracion_de_la_restriccion_no_pierde_registros(base_con_empleados):
    """Lleva un DELETE de deduplicación, así que hay que demostrar que no se
    come nada legítimo: la restricción vieja era más estricta, de modo que una
    base ya migrada no tiene duplicados que la nueva rechace."""
    url, cfg = base_con_empleados
    antes = uno(url, "SELECT COUNT(*) FROM registros_asistencia")

    command.upgrade(cfg, "head")

    assert uno(url, "SELECT COUNT(*) FROM registros_asistencia") == antes


def test_el_downgrade_restaura_la_restriccion_vieja(base_con_empleados):
    """La vuelta atrás tiene que dejar la base como estaba, para que una
    instalación que revierta siga funcionando."""
    from sqlalchemy import create_engine, inspect

    url, cfg = base_con_empleados
    command.upgrade(cfg, "head")

    command.downgrade(cfg, "d4e5f6a7b8c9")

    eng = create_engine(url)
    try:
        actuales = {c["name"] for c in inspect(eng).get_unique_constraints("registros_asistencia")}
    finally:
        eng.dispose()
    assert "uq_registro_empleado_fecha_hora" in actuales
    assert "uq_registro_dispositivo_empleado_fecha_hora" not in actuales


# ═════════════════════════════════════════════════════════════════════════════
# Tarea 9: sincronización y reconciliación
#
# La fusión es un acto humano explícito (§8.3). Aquí no se adivina por
# parecido de nombre: el nombre que informó el aparato se muestra para que
# quien decide tenga con qué decidir, y nada más.
# ═════════════════════════════════════════════════════════════════════════════

from backend.reconciliacion_service import asociar_codigo, marcas_sin_credencial


# ── La pantalla «Marcas sin Empleado Asociado» ───────────────────────────────

def test_un_codigo_sin_credencial_aparece_para_reconciliar(db, dos_dispositivos):
    """El criterio es el MISMO que decide el cálculo: código sin credencial.
    Así la pantalla muestra, por construcción, todo lo que se está quedando
    fuera de los informes y nada más."""
    a, _ = dos_dispositivos
    lunes = date(2026, 10, 13)
    _marca(db, a, "9999", "Fulano Desconocido", lunes, time(8, 0))
    _marca(db, a, "9999", "Fulano Desconocido", lunes, time(17, 0))

    pendientes = marcas_sin_credencial(db)

    mio = [p for p in pendientes if p["codigo"] == "9999"]
    assert len(mio) == 1
    assert mio[0]["dispositivo_id"] == a.id
    assert mio[0]["nombre_en_dispositivo"] == "Fulano Desconocido"
    # Agrupado: dos marcas del mismo código son UNA fila que hay que
    # reconciliar, no dos tareas.
    assert mio[0]["marcas"] == 2
    assert mio[0]["ultima_marca"] == "2026-10-13"


def test_un_codigo_con_credencial_no_aparece(db, dos_dispositivos):
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()
    _credencial(db, ana, a, "1001")
    _marca(db, a, "1001", "Pérez, Ana", date(2026, 10, 13), time(8, 0))

    assert [p for p in marcas_sin_credencial(db) if p["codigo"] == "1001"] == []


def test_el_nombre_distinto_en_el_aparato_ya_no_marca_a_nadie_como_sin_asociar(
        db, dos_dispositivos):
    """La mejora concreta sobre la pantalla anterior, que comparaba NOMBRES.

    El aparato llama «ANA PEREZ» a quien en la tabla es «Pérez, Ana». Antes
    eso la mostraba como sin asociar aunque estuviera perfectamente dada de
    alta, y el administrador no tenía nada que arreglar. Ahora lo que manda es
    la credencial."""
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()
    _credencial(db, ana, a, "1001")
    _marca(db, a, "1001", "ANA PEREZ", date(2026, 10, 13), time(8, 0))

    assert [p for p in marcas_sin_credencial(db) if p["codigo"] == "1001"] == []


def test_el_mismo_codigo_en_dos_aparatos_son_dos_pendientes_distintos(db, dos_dispositivos):
    """Sin separar por dispositivo, un solo «1001 sin asociar» esconde que hay
    dos personas distintas que reconciliar, y asociarlo una vez dejaría la
    otra fuera de los informes para siempre."""
    a, b = dos_dispositivos
    lunes = date(2026, 10, 13)
    _marca(db, a, "1001", "Uno", lunes, time(8, 0))
    _marca(db, b, "1001", "Otro", lunes, time(8, 0))

    pendientes = [p for p in marcas_sin_credencial(db) if p["codigo"] == "1001"]

    assert {p["dispositivo_id"] for p in pendientes} == {a.id, b.id}


def test_una_marca_sin_codigo_no_es_reconciliable(db, dos_dispositivos):
    """Sin código no hay credencial que crear: no se puede asociar a nadie, y
    mostrarla solo daría trabajo imposible."""
    a, _ = dos_dispositivos
    _marca(db, a, None, "Sin Codigo", date(2026, 10, 13), time(8, 0))

    assert [p for p in marcas_sin_credencial(db) if p["codigo"] is None] == []


# ── Asociar ──────────────────────────────────────────────────────────────────

def test_asociar_codigo_suelto_incorpora_sus_marcas_al_calculo(db, turno_muestra,
                                                               dos_dispositivos):
    """Criterio de aceptación de la Tarea 9, de punta a punta.

    Antes de asociar, la marca no cuenta como tardanza. Después, sí — y sin
    reprocesar nada, porque la identidad se resuelve en tiempo de consulta.
    Esa es la ventaja de no haber escrito el empleado resuelto en cada
    registro."""
    from backend.report_service import calcular_tardanzas_dia

    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana", turno_id=turno_muestra.id, activo=True)
    db.add(ana)
    db.commit()

    lunes = date(2026, 10, 13)
    _marca(db, a, "1001", "ANA PEREZ", lunes, time(8, 15))

    assert calcular_tardanzas_dia(db, lunes) == []

    asociar_codigo(db, dispositivo_id=a.id, codigo="1001", empleado_id=ana.id)

    tardanzas = calcular_tardanzas_dia(db, lunes)
    assert len(tardanzas) == 1
    assert tardanzas[0]["nombre"] == "Pérez, Ana"
    assert tardanzas[0]["tardanza_mins"] == 5
    # Y deja de estar pendiente.
    assert [p for p in marcas_sin_credencial(db) if p["codigo"] == "1001"] == []


def test_asociar_creando_un_empleado_nuevo(db, dos_dispositivos):
    """El otro camino: el código es de alguien que no está dado de alta. Se
    crea la persona y su credencial en un paso."""
    a, _ = dos_dispositivos
    _marca(db, a, "5555", "Nuevo Ingreso", date(2026, 10, 13), time(8, 0))

    cred = asociar_codigo(db, dispositivo_id=a.id, codigo="5555",
                          nombre_nuevo="Ramírez, Sofía")

    assert cred.empleado.nombre == "Ramírez, Sofía"
    assert cred.empleado.activo is True
    assert cred.codigo_en_equipo == "5555"


def test_asociar_exige_saber_de_que_dispositivo_viene(db, dos_dispositivos):
    """Sin dispositivo no se puede crear la credencial, porque el mismo código
    puede ser de dos personas en aparatos distintos."""
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()

    with pytest.raises(ValueError, match="dispositivo"):
        asociar_codigo(db, dispositivo_id=None, codigo="1001", empleado_id=ana.id)


def test_asociar_rechaza_un_codigo_ya_asociado(db, dos_dispositivos):
    """Reasociar en silencio movería marcas de una persona a otra sin que
    nadie lo viera. Se falla en voz alta y el administrador decide."""
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    luis = Empleado(nombre="Gómez, Luis")
    db.add_all([ana, luis])
    db.commit()
    asociar_codigo(db, dispositivo_id=a.id, codigo="1001", empleado_id=ana.id)

    with pytest.raises(ValueError, match="ya está asociado"):
        asociar_codigo(db, dispositivo_id=a.id, codigo="1001", empleado_id=luis.id)


def test_asociar_exige_un_empleado_o_un_nombre_pero_no_ambos(db, dos_dispositivos):
    a, _ = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    db.add(ana)
    db.commit()

    with pytest.raises(ValueError):
        asociar_codigo(db, dispositivo_id=a.id, codigo="1001")
    with pytest.raises(ValueError):
        asociar_codigo(db, dispositivo_id=a.id, codigo="1001",
                       empleado_id=ana.id, nombre_nuevo="Otro")


def test_asociar_el_mismo_codigo_en_dos_aparatos_a_dos_personas(db, dos_dispositivos):
    """Lo que la unicidad por (dispositivo, código) permite y la vieja por
    código habría impedido."""
    a, b = dos_dispositivos
    ana = Empleado(nombre="Pérez, Ana")
    luis = Empleado(nombre="Gómez, Luis")
    db.add_all([ana, luis])
    db.commit()

    asociar_codigo(db, dispositivo_id=a.id, codigo="1001", empleado_id=ana.id)
    asociar_codigo(db, dispositivo_id=b.id, codigo="1001", empleado_id=luis.id)

    assert resolver_empleado(db, a.id, "1001").nombre == "Pérez, Ana"
    assert resolver_empleado(db, b.id, "1001").nombre == "Gómez, Luis"


# ── sync_empleados ───────────────────────────────────────────────────────────

def _usuarios_del_aparato(monkeypatch, usuarios):
    """Sustituye la consulta al aparato: aquí se prueba la lógica de
    identidad, no la red, que está caracterizada aparte.

    Desde la Tarea 11 la costura es `listar_enrolados`, que pasa por el
    contrato de adaptador, y los usuarios vienen con las claves del CONTRATO
    (`codigo`, `nombre`), no con las de Hikvision (`employeeNo`, `name`):
    `sync_empleados` ya no sabe de qué marca es el aparato."""
    import backend.sync_empleados as se
    monkeypatch.setattr(se, "listar_enrolados",
                        lambda dispositivo, cb=None: usuarios)


def test_sync_crea_el_empleado_y_su_credencial(db, sede, monkeypatch):
    """Sincronizar ya no es solo crear empleados: es crear la credencial que
    liga a cada persona con el equipo donde se enroló. Sin ella, el empleado
    existe y sus marcas no resuelven."""
    from backend.sync_empleados import sync_empleados

    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 numero_serie="SN-SYNC")
    _usuarios_del_aparato(monkeypatch, [{"codigo": "1001", "nombre": "Pérez, Ana"}])

    res = sync_empleados(db, dispositivo_id=d.id)

    assert res["creados"] == 1
    assert res["credenciales_creadas"] == 1
    assert resolver_empleado(db, d.id, "1001").nombre == "Pérez, Ana"


def test_sync_no_duplica_a_quien_ya_existia_antes_de_esta_fase(db, sede, monkeypatch):
    """El camino que evita partir un histórico en dos.

    Hay empleados dados de alta antes de la Fase 1b, con su código en
    `employee_id` y sin credencial. Sincronizar les cuelga la credencial a
    ELLOS en vez de crear una segunda persona con el mismo nombre."""
    from backend.sync_empleados import sync_empleados

    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 numero_serie="SN-SYNC")
    antiguo = Empleado(employee_id="1001", nombre="Pérez, Ana",
                       departamento="Sistemas", activo=True)
    db.add(antiguo)
    db.commit()

    _usuarios_del_aparato(monkeypatch, [{"codigo": "1001", "nombre": "Pérez, Ana"}])
    res = sync_empleados(db, dispositivo_id=d.id)

    assert res["creados"] == 0
    assert res["credenciales_creadas"] == 1
    assert db.query(Empleado).filter_by(nombre="Pérez, Ana").count() == 1
    # Y conserva lo que ya tenía configurado.
    assert resolver_empleado(db, d.id, "1001").departamento == "Sistemas"


def test_sync_es_idempotente(db, sede, monkeypatch):
    """Se ejecuta a mano desde la interfaz, y a veces dos veces seguidas."""
    from backend.sync_empleados import sync_empleados

    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 numero_serie="SN-SYNC")
    _usuarios_del_aparato(monkeypatch, [{"codigo": "1001", "nombre": "Pérez, Ana"}])

    sync_empleados(db, dispositivo_id=d.id)
    res = sync_empleados(db, dispositivo_id=d.id)

    assert res["creados"] == 0
    assert res["credenciales_creadas"] == 0
    assert db.query(EmpleadoCredencial).filter_by(dispositivo_id=d.id).count() == 1


def test_sync_actualiza_el_nombre_sin_crear_nada(db, sede, monkeypatch):
    """Conducta heredada que se conserva: si el nombre cambió en el aparato,
    se actualiza. Nunca elimina."""
    from backend.sync_empleados import sync_empleados

    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 numero_serie="SN-SYNC")
    _usuarios_del_aparato(monkeypatch, [{"codigo": "1001", "nombre": "Pérez, Ana"}])
    sync_empleados(db, dispositivo_id=d.id)

    _usuarios_del_aparato(monkeypatch, [{"codigo": "1001", "nombre": "Pérez Ruiz, Ana"}])
    res = sync_empleados(db, dispositivo_id=d.id)

    assert res["actualizados"] == 1
    assert res["creados"] == 0
    assert resolver_empleado(db, d.id, "1001").nombre == "Pérez Ruiz, Ana"


def test_sync_sin_dispositivo_usa_el_unico_activo(db, sede, monkeypatch):
    """Comodidad para la instalación de hoy, que tiene un solo aparato: el
    endpoint heredado sigue funcionando sin cambios."""
    from backend.sync_empleados import sync_empleados

    d, _ = registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1",
                                 numero_serie="SN-SYNC")
    _usuarios_del_aparato(monkeypatch, [{"codigo": "1001", "nombre": "Pérez, Ana"}])

    res = sync_empleados(db)

    assert res["dispositivo_id"] == d.id


def test_sync_con_varios_dispositivos_exige_elegir(db, sede, monkeypatch):
    """Y aquí no se adivina. Colgar las credenciales del aparato equivocado
    las haría irresolubles, y la persona desaparecería de los informes sin
    que nada fallara. Se falla en voz alta."""
    from backend.sync_empleados import sync_empleados

    registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.1", numero_serie="SN-A")
    registrar_dispositivo(db, sede.id, "hikvision", "10.0.0.2", numero_serie="SN-B")
    _usuarios_del_aparato(monkeypatch, [{"codigo": "1001", "nombre": "Pérez, Ana"}])

    with pytest.raises(ValueError, match="varios dispositivos"):
        sync_empleados(db)


def test_sync_sin_ningun_dispositivo_lo_dice_claro(db, monkeypatch):
    """Una instalación nueva que sincroniza antes de dar de alta su aparato
    tiene que recibir una instrucción, no un fallo opaco."""
    from backend.sync_empleados import sync_empleados

    _usuarios_del_aparato(monkeypatch, [{"codigo": "1001", "nombre": "Pérez, Ana"}])

    with pytest.raises(ValueError, match="Dá de alta"):
        sync_empleados(db)
