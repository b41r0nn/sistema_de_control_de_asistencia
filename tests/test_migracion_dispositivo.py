"""
tests/test_migracion_dispositivo.py
La migración con paso de datos de la Tarea 5 del plan
2026-11-10-plataforma-multibiometrico.

Corre ALEMBIC DE VERDAD sobre una base de archivo con el esquema viejo, en vez
de comprobar el modelo. Es la única forma de que la prueba signifique algo:
lo que puede salir mal aquí no es la declaración de la columna, es el paso de
datos sobre una base real, y un error ahí no se deshace.

Constante global del plan: «Migraciones siempre con paso de datos: ninguna
instalación existente pierde registros».

LÍMITE DE ESTA PRUEBA
Corre contra SQLite, no contra PostgreSQL. La migración no usa nada
específico del motor, pero la diferencia muerde: en la Tarea 4 el
`server_default` de un booleano pasaba en SQLite y habría fallado en
Postgres. Queda por verificar contra el motor real antes de desplegar.
"""
import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Última revisión antes del trabajo de esta plataforma. Sellar aquí y subir a
# head ejecuta solo las migraciones nuevas, sin arrastrar la baseline
# heredada, que usa construcciones de PostgreSQL que SQLite no entiende.
REVISION_PREVIA = "c9d1e2f3a4b5"

# El esquema de `registros_asistencia` TAL COMO ESTÁ HOY, antes de la
# migración. Escrito a mano y no derivado de los modelos: si se derivara,
# `models.py` ya traería `dispositivo_id` y la prueba no probaría la
# migración, sino a sí misma.
ESQUEMA_VIEJO = """
CREATE TABLE registros_asistencia (
    id              INTEGER NOT NULL PRIMARY KEY,
    empleado_id     VARCHAR,
    nombre_empleado VARCHAR,
    fecha           DATE,
    hora            TIME,
    tipo_evento     VARCHAR,
    evento_raw      VARCHAR
);
"""

REGISTROS_PREVIOS = [
    ("1001", "Ana Ejemplo Uno",   "2026-10-13", "07:52:10", "Fingerprint Recognition Passed"),
    ("1002", "Bruno Ejemplo Dos", "2026-10-13", "07:58:41", "Face Authentication Passed"),
    ("1003", "Carla Ejemplo Tres", "2026-10-13", "08:03:05", "Card Authentication Passed"),
]


def _config(url):
    cfg = Config(os.path.join(RAIZ, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(RAIZ, "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture
def base_esquema_viejo(tmp_path, monkeypatch):
    """Una base con el esquema de hoy, tres registros y ninguna sede ni
    dispositivo. Es la foto de la instalación de REDIHOS antes de migrar."""
    archivo = tmp_path / "vieja.db"
    url = f"sqlite:///{archivo.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)

    eng = create_engine(url)
    with eng.begin() as con:
        con.execute(text(ESQUEMA_VIEJO))
        for emp, nombre, fecha, hora, tipo in REGISTROS_PREVIOS:
            con.execute(
                text("INSERT INTO registros_asistencia "
                     "(empleado_id, nombre_empleado, fecha, hora, tipo_evento, evento_raw) "
                     "VALUES (:e, :n, :f, :h, :t, :r)"),
                {"e": emp, "n": nombre, "f": fecha, "h": hora, "t": tipo,
                 "r": f"{fecha}T{hora}-05:00"},
            )
    eng.dispose()

    cfg = _config(url)
    command.stamp(cfg, REVISION_PREVIA)
    return url, cfg


def _filas(url, consulta):
    eng = create_engine(url)
    try:
        with eng.begin() as con:
            return con.execute(text(consulta)).mappings().all()
    finally:
        eng.dispose()


def _uno(url, consulta):
    eng = create_engine(url)
    try:
        with eng.begin() as con:
            return con.execute(text(consulta)).scalar()
    finally:
        eng.dispose()


# ── El paso de datos ─────────────────────────────────────────────────────────

def test_migracion_asigna_todo_a_sede_y_dispositivo_por_defecto(base_esquema_viejo):
    """El criterio de aceptación de la Fase 1, literal: una base con el
    esquema viejo migra sin perder registros y queda con una sede y un
    dispositivo por defecto, sin ningún registro huérfano."""
    url, cfg = base_esquema_viejo

    command.upgrade(cfg, "head")

    assert _uno(url, "SELECT COUNT(*) FROM sedes") == 1
    assert _uno(url, "SELECT COUNT(*) FROM dispositivos") == 1
    assert _uno(url, "SELECT COUNT(*) FROM registros_asistencia") == len(REGISTROS_PREVIOS)
    assert _uno(url, "SELECT COUNT(*) FROM registros_asistencia "
                     "WHERE dispositivo_id IS NULL") == 0


def test_la_migracion_no_altera_ni_un_dato_de_los_registros(base_esquema_viejo):
    """Lo que importa de verdad: añadir la columna no puede tocar el
    contenido. Un informe de asistencia equivocado con datos reales de nómina
    es el coste que esta prueba evita."""
    url, cfg = base_esquema_viejo
    antes = _filas(url, "SELECT empleado_id, nombre_empleado, fecha, hora, "
                        "tipo_evento, evento_raw FROM registros_asistencia ORDER BY id")

    command.upgrade(cfg, "head")

    despues = _filas(url, "SELECT empleado_id, nombre_empleado, fecha, hora, "
                          "tipo_evento, evento_raw FROM registros_asistencia ORDER BY id")
    assert [dict(f) for f in despues] == [dict(f) for f in antes]


def test_todos_los_registros_apuntan_al_mismo_dispositivo_por_defecto(base_esquema_viejo):
    """Antes de migrar había un solo aparato, así que todo el histórico es
    suyo. Repartirlo entre varios sería inventar un dato que nadie tiene."""
    url, cfg = base_esquema_viejo

    command.upgrade(cfg, "head")

    disp_id = _uno(url, "SELECT id FROM dispositivos")
    assert _uno(url, "SELECT COUNT(DISTINCT dispositivo_id) "
                     "FROM registros_asistencia") == 1
    assert _uno(url, f"SELECT COUNT(*) FROM registros_asistencia "
                     f"WHERE dispositivo_id = {disp_id}") == len(REGISTROS_PREVIOS)


def test_el_dispositivo_por_defecto_se_crea_con_los_valores_del_entorno(base_esquema_viejo):
    """La configuración que hoy vive en `.env` y en `device_config.py` pasa a
    la fila, para que la extracción siga funcionando sin que nadie teclee
    nada. Es lo que convierte esta migración en indolora para REDIHOS."""
    url, cfg = base_esquema_viejo

    command.upgrade(cfg, "head")

    d = _filas(url, "SELECT * FROM dispositivos")[0]
    assert d["tipo"] == "hikvision"
    assert d["direccion"] == os.environ["DEVICE_IP"]
    assert d["usuario"] == os.environ["DEVICE_USER"]
    assert d["activo"] in (1, True)
    assert d["sede_id"] == _uno(url, "SELECT id FROM sedes")


def test_la_password_del_entorno_queda_cifrada_y_recuperable(base_esquema_viejo):
    """§7.7 del diseño, adelantado: tras migrar se extraen marcaciones «sin
    volver a teclear ninguna contraseña». Así que la clave de `.env` tiene que
    quedar guardada, y cifrada: en claro sería un retroceso respecto a hoy,
    donde al menos no está en la base."""
    url, cfg = base_esquema_viejo

    command.upgrade(cfg, "head")

    cifrada = _uno(url, "SELECT password_cifrada FROM dispositivos")
    en_claro = os.environ["DEVICE_PASS"]
    assert cifrada is not None
    assert en_claro not in cifrada

    from backend.crypto_service import desencriptar
    assert desencriptar(cifrada) == en_claro


def test_la_sede_por_defecto_usa_la_zona_horaria_del_producto(base_esquema_viejo):
    """La sede creada por la migración no puede nacer sin zona: §7.5 la mete
    en el cálculo del día."""
    url, cfg = base_esquema_viejo

    command.upgrade(cfg, "head")

    s = _filas(url, "SELECT * FROM sedes")[0]
    assert s["nombre"]
    assert s["zona_horaria"] == "America/Bogota"


# ── Casos que la migración tiene que sobrevivir ──────────────────────────────

def test_una_base_sin_historico_no_inventa_sede_ni_dispositivo(tmp_path, monkeypatch):
    """Una instalación nueva no tiene aparato que heredar. Crearle una sede
    «Principal» y un dispositivo apuntando a la IP del `.env` de otro sería
    sembrar basura que el administrador tendría que borrar a mano antes de
    configurar lo suyo."""
    archivo = tmp_path / "nueva.db"
    url = f"sqlite:///{archivo.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)

    eng = create_engine(url)
    with eng.begin() as con:
        con.execute(text(ESQUEMA_VIEJO))
    eng.dispose()

    cfg = _config(url)
    command.stamp(cfg, REVISION_PREVIA)
    command.upgrade(cfg, "head")

    assert _uno(url, "SELECT COUNT(*) FROM sedes") == 0
    assert _uno(url, "SELECT COUNT(*) FROM dispositivos") == 0
    # Y la columna existe igual, lista para el primer dispositivo que se dé
    # de alta desde la interfaz.
    assert _uno(url, "SELECT COUNT(*) FROM registros_asistencia "
                     "WHERE dispositivo_id IS NULL") == 0


def test_la_migracion_funciona_sin_las_variables_del_entorno(base_esquema_viejo, monkeypatch):
    """Si el `.env` no trae la configuración del aparato, la migración NO
    puede abortar dejando la base a medias ni tirar el histórico. Crea el
    dispositivo con lo que sabe, sin contraseña, y deja escrito en sus notas
    que hay que revisarlo."""
    url, cfg = base_esquema_viejo
    monkeypatch.delenv("DEVICE_IP", raising=False)
    monkeypatch.delenv("DEVICE_USER", raising=False)
    monkeypatch.delenv("DEVICE_PASS", raising=False)

    command.upgrade(cfg, "head")

    assert _uno(url, "SELECT COUNT(*) FROM registros_asistencia "
                     "WHERE dispositivo_id IS NULL") == 0
    d = _filas(url, "SELECT * FROM dispositivos")[0]
    assert d["password_cifrada"] is None
    assert d["nombre"] and "revisar" in d["nombre"].lower()


def test_el_downgrade_quita_la_columna_y_conserva_los_registros(base_esquema_viejo):
    """La vuelta atrás tiene que ser segura: se pierde la vinculación, que es
    inevitable, pero no un solo registro de asistencia."""
    url, cfg = base_esquema_viejo
    command.upgrade(cfg, "head")

    command.downgrade(cfg, "-1")

    assert _uno(url, "SELECT COUNT(*) FROM registros_asistencia") == len(REGISTROS_PREVIOS)
    columnas = {f["name"] for f in _filas(url, "PRAGMA table_info(registros_asistencia)")}
    assert "dispositivo_id" not in columnas
    assert {"empleado_id", "nombre_empleado", "fecha", "hora",
            "tipo_evento", "evento_raw"} <= columnas


def test_migrar_dos_veces_no_duplica_la_sede_ni_el_dispositivo(base_esquema_viejo):
    """Alembic no reejecuta una revisión ya aplicada, pero el arranque de
    `main.py` llama a `upgrade head` en cada inicio. Que un segundo arranque
    no duplique nada es la conducta que sostiene ese diseño."""
    url, cfg = base_esquema_viejo
    command.upgrade(cfg, "head")

    command.upgrade(cfg, "head")

    assert _uno(url, "SELECT COUNT(*) FROM sedes") == 1
    assert _uno(url, "SELECT COUNT(*) FROM dispositivos") == 1
