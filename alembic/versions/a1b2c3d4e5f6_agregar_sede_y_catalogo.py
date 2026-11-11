"""agregar_sede_y_catalogo

Tarea 3 del plan 2026-11-10-plataforma-multibiometrico.

Aditiva y sin paso de datos: solo crea las dos tablas nuevas. No toca ninguna
tabla existente, así que una base con el esquema viejo migra sin perder un
solo registro y sigue funcionando igual.

La sede y el dispositivo POR DEFECTO los crea la migración de la Tarea 5, que
es la que añade `dispositivo_id` a `registros_asistencia` y necesita a quién
asignar los registros que ya existen. Separarlo deja esta migración
reversible sin pérdida: su `downgrade` borra dos tablas que nadie referencia
todavía.

El catálogo NO se siembra aquí. Se siembra con `catalogo_service.init_catalogo`
en cada arranque, igual que `init_rbac` con los permisos: así cada marca que se
conquiste en las fases 5 a 9 entra en el despliegue siguiente sin migración
nueva, y el estado observado que se toque desde la interfaz durante la campaña
de pruebas no se pierde en el reinicio.

Revision ID: a1b2c3d4e5f6
Revises: c9d1e2f3a4b5
Create Date: 2026-11-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = 'c9d1e2f3a4b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'sedes',
        sa.Column('id', sa.Integer(), primary_key=True, index=True),
        sa.Column('nombre', sa.String(), nullable=False),
        sa.Column('direccion', sa.String(), nullable=True),
        # La zona horaria entra en el cálculo del día (diseño §7.5). El valor
        # por defecto es el del único cliente que hay hoy, para que una
        # instalación existente migre sin tener que declararla.
        sa.Column('zona_horaria', sa.String(), nullable=False,
                  server_default='America/Bogota'),
    )
    op.create_index('ix_sedes_nombre', 'sedes', ['nombre'], unique=True)

    op.create_table(
        'catalogo_modelos',
        sa.Column('id', sa.Integer(), primary_key=True, index=True),
        sa.Column('marca', sa.String(), nullable=False),
        # Clave del registro de adaptadores: une la fila con el código que
        # sabe hablar con el aparato.
        sa.Column('tipo', sa.String(), nullable=False),
        # Nulo = la fila habla de la marca y su protocolo, no de un equipo
        # concreto. Los modelos y firmwares concretos entran tras la campaña
        # de pruebas.
        sa.Column('modelo', sa.String(), nullable=True),
        sa.Column('firmware', sa.String(), nullable=True),
        # Taxonomía cerrada EN LA BASE DE DATOS, no solo en el código: un
        # script o una consulta a mano tienen que chocar igual. El valor por
        # defecto es el pesimista, para que un descuido nunca se lea como
        # «verificado».
        sa.Column('estado', sa.String(), nullable=False,
                  server_default='sin_verificar'),
        sa.Column('notas', sa.String(), nullable=True),
        # Ojo: PostgreSQL trata los NULL como distintos, así que esto NO
        # impide dos filas de la misma marca con modelo y firmware nulos, que
        # es la forma de las filas de la semilla. La idempotencia de
        # `init_catalogo` no descansa aquí, sino en buscar antes de insertar.
        sa.UniqueConstraint('tipo', 'modelo', 'firmware',
                            name='uq_catalogo_tipo_modelo_firmware'),
        sa.CheckConstraint(
            "estado IN ('verificado', 'en_pruebas', 'sin_verificar')",
            name='ck_catalogo_estado_conocido',
        ),
    )
    op.create_index('ix_catalogo_modelos_marca', 'catalogo_modelos', ['marca'])
    op.create_index('ix_catalogo_modelos_tipo', 'catalogo_modelos', ['tipo'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_catalogo_modelos_tipo', table_name='catalogo_modelos')
    op.drop_index('ix_catalogo_modelos_marca', table_name='catalogo_modelos')
    op.drop_table('catalogo_modelos')
    op.drop_index('ix_sedes_nombre', table_name='sedes')
    op.drop_table('sedes')
