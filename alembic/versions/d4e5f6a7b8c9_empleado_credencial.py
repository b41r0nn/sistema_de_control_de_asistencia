"""empleado_credencial

Tarea 6 del plan 2026-11-10-plataforma-multibiometrico. Abre la Fase 1b, la
que sí toca el núcleo.

Crea `empleado_credenciales` y pasa los datos: por cada `Empleado` con
`employee_id`, una credencial con ese mismo código contra el dispositivo
heredado. El histórico depende de esto: si una credencial se perdiera, las
marcas de esa persona dejarían de resolverse y desaparecería de los informes
sin que nada fallara.

QUÉ NO HACE
No borra `Empleado.employee_id`. Mientras el núcleo siga resolviendo por
igualdad de cadenas —hasta la Tarea 7— quitarlo dejaría al sistema sin
identidad. La columna se retira cuando nadie la lea.

Tampoco toca la restricción de unicidad de `registros_asistencia`: eso es la
Tarea 8, que la ancla al número de serie del aparato.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-11-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'empleado_credenciales',
        sa.Column('id', sa.Integer(), primary_key=True, index=True),
        sa.Column('empleado_id', sa.Integer(),
                  sa.ForeignKey('empleados.id', ondelete='CASCADE',
                                name='fk_credencial_empleado'),
                  nullable=False),
        sa.Column('dispositivo_id', sa.Integer(),
                  sa.ForeignKey('dispositivos.id', name='fk_credencial_dispositivo'),
                  nullable=False),
        sa.Column('codigo_en_equipo', sa.String(), nullable=False),
        # La unicidad es por dispositivo Y código, no por código: el 1001 del
        # aparato A y el 1001 del aparato B son dos personas posibles.
        sa.UniqueConstraint('dispositivo_id', 'codigo_en_equipo',
                            name='uq_credencial_dispositivo_codigo'),
    )
    op.create_index('ix_empleado_credenciales_empleado_id',
                    'empleado_credenciales', ['empleado_id'])
    op.create_index('ix_empleado_credenciales_dispositivo_id',
                    'empleado_credenciales', ['dispositivo_id'])
    op.create_index('ix_empleado_credenciales_codigo_en_equipo',
                    'empleado_credenciales', ['codigo_en_equipo'])

    con = op.get_bind()

    # ── Paso de datos ────────────────────────────────────────────────────────
    # El dispositivo heredado lo creó la migración de la Tarea 5, y solo si
    # había histórico. Sin dispositivo no hay a qué colgar las credenciales:
    # una instalación nueva las creará al dar de alta su aparato y
    # sincronizar (Tarea 9).
    disp_id = con.execute(
        sa.text("SELECT id FROM dispositivos ORDER BY id LIMIT 1")
    ).scalar()
    if disp_id is None:
        return

    # `employee_id` admite nulo: hay empleados dados de alta a mano que nunca
    # marcaron. Inventarles una credencial con código nulo crearía una fila
    # que no resuelve nada y que además chocaría con la unicidad en cuanto
    # hubiera dos.
    empleados = con.execute(
        sa.text("SELECT id, employee_id FROM empleados "
                "WHERE employee_id IS NOT NULL AND employee_id <> ''")
    ).mappings().all()

    for e in empleados:
        # Idempotente por si la fila ya estuviera: la unicidad por
        # (dispositivo, código) haría fallar la migración entera, y una
        # migración que aborta a mitad es peor que una que no hace nada.
        ya = con.execute(
            sa.text("SELECT 1 FROM empleado_credenciales "
                    "WHERE dispositivo_id = :d AND codigo_en_equipo = :c"),
            {"d": disp_id, "c": e["employee_id"]},
        ).scalar()
        if ya:
            continue
        con.execute(
            sa.text("INSERT INTO empleado_credenciales "
                    "(empleado_id, dispositivo_id, codigo_en_equipo) "
                    "VALUES (:e, :d, :c)"),
            {"e": e["id"], "d": disp_id, "c": e["employee_id"]},
        )


def downgrade() -> None:
    """Downgrade schema.

    Se pierden las credenciales, que es inevitable. `Empleado.employee_id`
    sigue ahí, así que el sistema vuelve a resolver la identidad por igualdad
    de cadenas y no queda inservible.
    """
    op.drop_index('ix_empleado_credenciales_codigo_en_equipo',
                  table_name='empleado_credenciales')
    op.drop_index('ix_empleado_credenciales_dispositivo_id',
                  table_name='empleado_credenciales')
    op.drop_index('ix_empleado_credenciales_empleado_id',
                  table_name='empleado_credenciales')
    op.drop_table('empleado_credenciales')
