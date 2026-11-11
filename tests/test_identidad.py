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
