"""unicidad_por_serie

Tarea 8 del plan 2026-11-10-plataforma-multibiometrico.

Lleva la restricción de unicidad de `registros_asistencia` de
`(empleado_id, fecha, hora)` a `(dispositivo_id, empleado_id, fecha, hora)`.

POR QUÉ HACE FALTA
`empleado_id` guarda el CÓDIGO que reportó el aparato, no una identidad
global. Con dos equipos, el 1001 del aparato A y el 1001 del aparato B pueden
ser dos personas, y la restricción vieja impediría guardar la segunda marca:
descartaría silenciosamente la asistencia de alguien por colisión de un
código ajeno.

SE CONSERVA `postgresql_nulls_not_distinct=True`
Viene de `b7c4e19a2f30` y existe porque `empleado_id` puede ser NULO en el
camino de respaldo por nombre. Sin esa opción, PostgreSQL trata cada NULL
como distinto y la restricción no muerde justo en las marcas que más la
necesitan. SQLite ignora el argumento por estar prefijado con el dialecto.

POR QUÉ EL ANCLAJE AL NÚMERO DE SERIE NO ES UNA COLUMNA
Una restricción de unicidad no puede abarcar dos tablas, y `numero_serie`
vive en `dispositivos`. El anclaje se consigue haciendo que `dispositivo_id`
sea ESTABLE: dar de alta un dispositivo cuya serie ya existe reutiliza la
fila en vez de crear otra, y el borrado es lógico. Eso está en
`backend/dispositivo_service.py`, no aquí. Meter la serie en cada registro
duplicaría el dato y no resolvería nada.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-11-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, Sequence[str], None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOMBRE_VIEJO = "uq_registro_empleado_fecha_hora"
NOMBRE_NUEVO = "uq_registro_dispositivo_empleado_fecha_hora"


def _restricciones(con):
    """Los nombres de las restricciones UNIQUE de `registros_asistencia`.

    Se consulta en vez de asumir: la instalación de REDIHOS tiene la vieja,
    pero una base creada por `create_all` desde `models.py` NO la tiene,
    porque el modelo nunca la declaró. Intentar borrar una restricción que no
    existe abortaría la migración.
    """
    insp = sa.inspect(con)
    return {c["name"] for c in insp.get_unique_constraints("registros_asistencia")}


def upgrade() -> None:
    """Upgrade schema."""
    con = op.get_bind()
    existentes = _restricciones(con)

    # Quitar duplicados que la restricción NUEVA no admitiría. La vieja era
    # más estricta (no miraba el dispositivo), así que en una base migrada no
    # debería haber ninguno; se limpia igual por si la base viene de una
    # instalación sin la restricción vieja. Se conserva el id menor de cada
    # grupo, igual que hizo `b7c4e19a2f30`.
    op.execute("""
        DELETE FROM registros_asistencia
        WHERE id NOT IN (
            SELECT MIN(id)
            FROM registros_asistencia
            GROUP BY dispositivo_id, empleado_id, fecha, hora
        )
    """)

    # batch: en SQLite recrear la tabla es la única forma de cambiar una
    # restricción; en PostgreSQL son ALTER normales.
    with op.batch_alter_table('registros_asistencia') as batch:
        if NOMBRE_VIEJO in existentes:
            batch.drop_constraint(NOMBRE_VIEJO, type_='unique')
        batch.create_unique_constraint(
            NOMBRE_NUEVO,
            ['dispositivo_id', 'empleado_id', 'fecha', 'hora'],
            postgresql_nulls_not_distinct=True,
        )


def downgrade() -> None:
    """Downgrade schema.

    Vuelve a la restricción vieja. Hay que deduplicar antes: la vieja es MÁS
    estricta, así que marcas legítimas de dos aparatos distintos con el mismo
    código, fecha y hora chocarían. Se conserva la de id menor, lo que
    significa perder la del otro aparato: es una pérdida real, inherente a
    volver a un modelo que no sabe de dispositivos, y por eso queda escrita
    aquí.
    """
    con = op.get_bind()
    existentes = _restricciones(con)

    op.execute("""
        DELETE FROM registros_asistencia
        WHERE id NOT IN (
            SELECT MIN(id)
            FROM registros_asistencia
            GROUP BY empleado_id, fecha, hora
        )
    """)

    with op.batch_alter_table('registros_asistencia') as batch:
        if NOMBRE_NUEVO in existentes:
            batch.drop_constraint(NOMBRE_NUEVO, type_='unique')
        batch.create_unique_constraint(
            NOMBRE_VIEJO,
            ['empleado_id', 'fecha', 'hora'],
            postgresql_nulls_not_distinct=True,
        )
