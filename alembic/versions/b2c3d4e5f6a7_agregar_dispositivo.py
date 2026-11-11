"""agregar_dispositivo

Tarea 4 del plan 2026-11-10-plataforma-multibiometrico.

Aditiva y sin paso de datos: crea `dispositivos`, que depende de `sedes` de la
migración anterior. No toca ninguna tabla existente.

La sede y el dispositivo POR DEFECTO los crea la migración de la Tarea 5, que
es la que añade `dispositivo_id` a `registros_asistencia` y necesita a quién
asignar los registros que ya existen. Aquí la tabla nace vacía, así que el
`downgrade` es limpio.

SOBRE LA CONTRASEÑA
`password_cifrada` guarda un token Fernet, nunca la contraseña. Se escribe por
la propiedad `password` del modelo, que cifra al asignar. Una copia de esta
tabla sin la FERNET_KEY de su instancia es inservible para recuperar
credenciales, que es justo lo que §7.7 del diseño exige del procedimiento de
respaldo.

SOBRE EL NÚMERO DE SERIE
Único, pero NULLABLE. La serie se conoce al hablar con el aparato, no al
teclear su IP. PostgreSQL trata los NULL como distintos, así que varios
dispositivos recién dados de alta y todavía sin identificar conviven sin
chocar; eso es deliberado y hay prueba de ello.

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-11-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dispositivos',
        sa.Column('id', sa.Integer(), primary_key=True, index=True),
        sa.Column('sede_id', sa.Integer(), sa.ForeignKey('sedes.id'), nullable=False),
        # Clave del registro de adaptadores, la misma de catalogo_modelos.tipo.
        sa.Column('tipo', sa.String(), nullable=False),
        # Etiqueta legible: una IP es un mal nombre en un informe de fallo que
        # lee un administrador (Tarea 15).
        sa.Column('nombre', sa.String(), nullable=True),
        sa.Column('direccion', sa.String(), nullable=False),
        sa.Column('puerto', sa.Integer(), nullable=False, server_default='80'),
        # Nulo: un ZKTeco por empuje no tiene credenciales que consultar.
        sa.Column('usuario', sa.String(), nullable=True),
        # Token Fernet. Nunca la contraseña.
        sa.Column('password_cifrada', sa.String(), nullable=True),
        sa.Column('numero_serie', sa.String(), nullable=True),
        # Estado OBSERVADO en este aparato, distinto del que el producto
        # declara para su marca en catalogo_modelos. Misma taxonomía cerrada y
        # mismo valor por defecto pesimista.
        sa.Column('estado_compatibilidad', sa.String(), nullable=False,
                  server_default='sin_verificar'),
        # Borrado lógico: los registros de asistencia referencian el
        # dispositivo, así que nunca se borra físicamente (Tarea 8).
        sa.Column('activo', sa.Boolean(), nullable=False,
                  server_default=sa.text('true')),
        sa.Column('ultima_marcacion', sa.DateTime(), nullable=True),
        # Los tres juntos son el «resultado de la última prueba de conexión»
        # de §8.1. En nulo significan «sin probar», que no es lo mismo que
        # «probado y falló».
        sa.Column('ultima_prueba_en', sa.DateTime(), nullable=True),
        sa.Column('ultima_prueba_ok', sa.Boolean(), nullable=True),
        sa.Column('ultima_prueba_mensaje', sa.String(), nullable=True),
        sa.CheckConstraint(
            "estado_compatibilidad IN ('verificado', 'en_pruebas', 'sin_verificar')",
            name='ck_dispositivo_estado_conocido',
        ),
    )
    op.create_index('ix_dispositivos_sede_id', 'dispositivos', ['sede_id'])
    op.create_index('ix_dispositivos_tipo', 'dispositivos', ['tipo'])
    op.create_index('ix_dispositivos_numero_serie', 'dispositivos',
                    ['numero_serie'], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_dispositivos_numero_serie', table_name='dispositivos')
    op.drop_index('ix_dispositivos_tipo', table_name='dispositivos')
    op.drop_index('ix_dispositivos_sede_id', table_name='dispositivos')
    op.drop_table('dispositivos')
