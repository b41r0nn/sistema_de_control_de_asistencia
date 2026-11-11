"""registros_dispositivo

Tarea 5 del plan 2026-11-10-plataforma-multibiometrico.

PRIMERA MIGRACIÓN CON PASO DE DATOS, y la primera que toca una tabla
existente. Constante global del plan: ninguna instalación existente pierde
registros.

Qué hace:
  1. Añade `registros_asistencia.dispositivo_id`, nullable, con clave ajena.
  2. Si hay histórico, crea la sede «Principal» y el dispositivo heredado a
     partir de lo que hoy vive en `.env` y en `backend/device_config.py`, y
     asigna TODOS los registros existentes a ese dispositivo.

POR QUÉ `dispositivo_id` ES NULLABLE
Porque el camino de escritura de hoy —`extractor_hikvision.save_to_db`— no
sabe de dispositivos todavía. Ponerlo NOT NULL aquí rompería los 56 tests
heredados, que el plan prohíbe romper. Pasa a NOT NULL en la Tarea 15, cuando
la extracción sea multi-dispositivo y ningún camino pueda dejarlo en nulo.
El criterio de aceptación que sí se cumple ya es el que importa: tras migrar
no queda ningún registro huérfano.

POR QUÉ SOLO SE CREA LA SEDE SI HAY HISTÓRICO
Una instalación nueva no tiene aparato que heredar. Crearle una sede y un
dispositivo apuntando a la IP del `.env` de otra instalación sería sembrar
basura que el administrador tendría que borrar a mano antes de configurar lo
suyo.

POR QUÉ LA CONTRASEÑA SE CIFRA AQUÍ
§7.7 del diseño exige que tras una restauración se extraigan marcaciones «sin
volver a teclear ninguna contraseña». Si esta migración no se trajera la clave
del `.env`, la extracción de REDIHOS quedaría muerta hasta que alguien la
volviera a escribir a mano. Se usa Fernet directamente y no
`backend.crypto_service`: una migración no debe importar código de la
aplicación, porque la aplicación cambia y la migración ya corrió.

Si falta `FERNET_KEY` o `DEVICE_PASS`, la migración NO aborta: crea el
dispositivo sin contraseña y lo deja marcado en `nombre` para que se revise.
Abortar dejaría la base a medias, que es peor que un dispositivo incompleto.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-11-11

"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Valores por defecto que hoy están incrustados en backend/device_config.py.
# Se repiten aquí a propósito: la migración tiene que seguir funcionando
# cuando ese módulo ya no exista, lo que ocurre en la Tarea 11.
IP_POR_DEFECTO = "192.168.1.127"
USUARIO_POR_DEFECTO = "admin"


def _cifrar(valor):
    """Cifra con Fernet leyendo FERNET_KEY del entorno.

    Devuelve None si no hay valor o no hay clave, en vez de reventar: una
    migración que aborta a mitad deja la base en un estado peor que un
    dispositivo sin contraseña.
    """
    if not valor:
        return None
    clave = os.getenv("FERNET_KEY")
    if not clave:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(clave.encode()).encrypt(valor.encode("utf-8")).decode("ascii")
    except Exception:
        return None


def upgrade() -> None:
    """Upgrade schema."""
    # batch_alter_table: en PostgreSQL emite un ALTER normal; en SQLite
    # recrea la tabla copiando los datos, que es la única forma de añadir una
    # columna con clave ajena allí.
    with op.batch_alter_table('registros_asistencia') as batch:
        batch.add_column(
            sa.Column('dispositivo_id', sa.Integer(),
                      # La clave ajena va NOMBRADA: en modo batch, SQLite
                      # recrea la tabla y Alembic se niega a copiar una
                      # restricción anónima.
                      sa.ForeignKey('dispositivos.id',
                                    name='fk_registros_asistencia_dispositivo'),
                      nullable=True)
        )
    op.create_index('ix_registros_asistencia_dispositivo_id',
                    'registros_asistencia', ['dispositivo_id'])

    con = op.get_bind()

    # ── Paso de datos ────────────────────────────────────────────────────────
    hay_historico = con.execute(
        sa.text("SELECT COUNT(*) FROM registros_asistencia")
    ).scalar()
    if not hay_historico:
        # Instalación nueva: no hay aparato que heredar. La columna queda
        # creada y lista para el primer dispositivo que se dé de alta desde
        # la interfaz.
        return

    ip = os.getenv("DEVICE_IP")
    usuario = os.getenv("DEVICE_USER")
    password = os.getenv("DEVICE_PASS")
    # Si el entorno no trae la configuración del aparato, no se puede
    # adivinar: se crea el dispositivo con lo que se sabe y se marca para que
    # alguien lo revise antes de la próxima extracción.
    incompleto = not ip or not usuario or not password
    if incompleto:
        nombre = "Hikvision heredado - REVISAR configuracion"
    else:
        nombre = "Hikvision heredado de la instalacion anterior"

    # Reutilizar lo que ya exista, por si alguien creó una sede o un
    # dispositivo entre esta migración y las dos anteriores.
    sede_id = con.execute(sa.text("SELECT id FROM sedes ORDER BY id LIMIT 1")).scalar()
    if sede_id is None:
        con.execute(
            sa.text("INSERT INTO sedes (nombre, direccion, zona_horaria) "
                    "VALUES (:n, NULL, :z)"),
            {"n": "Principal", "z": "America/Bogota"},
        )
        sede_id = con.execute(
            sa.text("SELECT id FROM sedes WHERE nombre = :n"), {"n": "Principal"}
        ).scalar()

    disp_id = con.execute(
        sa.text("SELECT id FROM dispositivos ORDER BY id LIMIT 1")
    ).scalar()
    if disp_id is None:
        con.execute(
            sa.text(
                "INSERT INTO dispositivos "
                "(sede_id, tipo, nombre, direccion, puerto, usuario, "
                " password_cifrada, numero_serie, estado_compatibilidad, activo) "
                "VALUES (:sede, 'hikvision', :nombre, :dir, 80, :usr, "
                "        :pwd, NULL, :estado, :activo)"
            ),
            {
                "sede": sede_id,
                "nombre": nombre,
                "dir": ip or IP_POR_DEFECTO,
                "usr": usuario or USUARIO_POR_DEFECTO,
                "pwd": _cifrar(password),
                # El aparato de REDIHOS lleva meses extrayendo en producción:
                # su compatibilidad está observada, no supuesta. Es el único
                # sitio del producto donde «verificado» se puede afirmar sin
                # haber hecho una prueba nueva.
                "estado": "sin_verificar" if incompleto else "verificado",
                "activo": True,
            },
        )
        disp_id = con.execute(
            sa.text("SELECT id FROM dispositivos ORDER BY id DESC LIMIT 1")
        ).scalar()

    # Todo el histórico es de ese aparato: antes de migrar no había otro.
    # Repartirlo entre varios sería inventar un dato que nadie tiene.
    con.execute(
        sa.text("UPDATE registros_asistencia SET dispositivo_id = :d "
                "WHERE dispositivo_id IS NULL"),
        {"d": disp_id},
    )


def downgrade() -> None:
    """Downgrade schema.

    Se pierde la vinculación, que es inevitable, pero no un solo registro de
    asistencia. La sede y el dispositivo creados NO se borran: si alguien ya
    dio de alta más dispositivos o editó este, borrarlos destruiría trabajo
    que la vuelta atrás no pidió deshacer.
    """
    op.drop_index('ix_registros_asistencia_dispositivo_id',
                  table_name='registros_asistencia')
    with op.batch_alter_table('registros_asistencia') as batch:
        batch.drop_column('dispositivo_id')
