"""
tests/ayuda_migraciones.py
Arnés compartido para probar migraciones corriendo Alembic de verdad.

Sin prefijo `test_` a propósito: pytest no debe recolectarlo.

Por qué las migraciones se prueban así y no contra los modelos: lo que puede
salir mal en una migración con paso de datos no es la declaración de la
columna, es el paso de datos sobre una base real. Y el esquema de partida se
escribe A MANO, no se deriva de `models.py`: si se derivara, los modelos ya
traerían las columnas nuevas y la prueba se estaría probando a sí misma.

LÍMITE COMÚN A TODAS ESTAS PRUEBAS
Corren contra SQLite. `batch_alter_table` recrea la tabla en SQLite y emite un
ALTER normal en PostgreSQL, así que el camino que se ejercita aquí NO es el
que corre en producción. En la Tarea 4 un `server_default` de booleano pasaba
en SQLite y habría fallado en Postgres. Verificar contra el motor real antes
de desplegar.
"""
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Última revisión anterior al trabajo de esta plataforma. Sellar aquí y subir
# a head ejecuta solo las migraciones nuevas, sin arrastrar la baseline
# heredada, que usa construcciones de PostgreSQL que SQLite no entiende.
REVISION_PREVIA = "c9d1e2f3a4b5"

# El esquema de `registros_asistencia` TAL COMO ESTÁ HOY, antes de las
# migraciones de esta plataforma.
# Incluye la restricción de unicidad que `b7c4e19a2f30` creó en producción.
# Está aquí aunque `models.py` NO la declare —una divergencia heredada entre
# el modelo y la base— porque la Tarea 8 la sustituye, y una prueba que la
# sustituyera sobre una tabla que no la tiene no probaría nada.
TABLA_REGISTROS = """
CREATE TABLE registros_asistencia (
    id              INTEGER NOT NULL PRIMARY KEY,
    empleado_id     VARCHAR,
    nombre_empleado VARCHAR,
    fecha           DATE,
    hora            TIME,
    tipo_evento     VARCHAR,
    evento_raw      VARCHAR,
    CONSTRAINT uq_registro_empleado_fecha_hora UNIQUE (empleado_id, fecha, hora)
);
"""

# `empleados` tal como está hoy: el código del biométrico vive en
# `employee_id`, como columna de la persona. Es justo lo que la Fase 1b
# desmonta.
TABLA_EMPLEADOS = """
CREATE TABLE empleados (
    id                 INTEGER NOT NULL PRIMARY KEY,
    employee_id        VARCHAR UNIQUE,
    nombre             VARCHAR NOT NULL,
    departamento       VARCHAR,
    turno_id           INTEGER,
    activo             BOOLEAN NOT NULL DEFAULT 1,
    hora_entrada       TIME,
    tolerancia_minutos INTEGER
);
"""


def config(url):
    cfg = Config(os.path.join(RAIZ, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(RAIZ, "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def crear_base_vieja(archivo, monkeypatch, registros=(), empleados=()):
    """Monta una base con el esquema de hoy y los datos que se le pasen.

    `registros`: tuplas (empleado_id, nombre, fecha, hora, tipo_evento).
    `empleados`: tuplas (employee_id, nombre).

    Devuelve la URL de la base, ya sellada en la revisión previa.

    Pide `monkeypatch` y fija `DATABASE_URL` ANTES de sellar, y no es un
    detalle: `alembic/env.py` sobrescribe `sqlalchemy.url` con esa variable.
    Sellar con la variable apuntando a otra parte sella la base equivocada, y
    el `upgrade` siguiente arranca desde cero y corre la baseline heredada,
    que choca con las tablas que esta función acaba de crear a mano.
    """
    url = f"sqlite:///{archivo.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    eng = create_engine(url)
    with eng.begin() as con:
        con.execute(text(TABLA_REGISTROS))
        con.execute(text(TABLA_EMPLEADOS))
        for emp, nombre, fecha, hora, tipo in registros:
            con.execute(
                text("INSERT INTO registros_asistencia "
                     "(empleado_id, nombre_empleado, fecha, hora, tipo_evento, evento_raw) "
                     "VALUES (:e, :n, :f, :h, :t, :r)"),
                {"e": emp, "n": nombre, "f": fecha, "h": hora, "t": tipo,
                 "r": f"{fecha}T{hora}-05:00"},
            )
        for cod, nombre in empleados:
            con.execute(
                text("INSERT INTO empleados (employee_id, nombre) VALUES (:c, :n)"),
                {"c": cod, "n": nombre},
            )
    eng.dispose()

    command.stamp(config(url), REVISION_PREVIA)
    return url


def filas(url, consulta, **params):
    eng = create_engine(url)
    try:
        with eng.begin() as con:
            return con.execute(text(consulta), params).mappings().all()
    finally:
        eng.dispose()


def uno(url, consulta, **params):
    eng = create_engine(url)
    try:
        with eng.begin() as con:
            return con.execute(text(consulta), params).scalar()
    finally:
        eng.dispose()
