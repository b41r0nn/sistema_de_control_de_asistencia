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
