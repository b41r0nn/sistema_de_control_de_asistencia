from sqlalchemy import (
    Column, Integer, SmallInteger, String, Date, DateTime, Time, Boolean, ForeignKey, UniqueConstraint, CheckConstraint
)
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from .database import Base


class Turno(Base):
    __tablename__ = "turnos"

    id                  = Column(Integer, primary_key=True, index=True)
    nombre              = Column(String, nullable=False)          # ej. "Turno A", "Administrativo"
    hora_entrada        = Column(Time, nullable=False)            # DEPRECADO: leer desde turno_horario
    hora_salida         = Column(Time, nullable=True)             # ej. 17:00 (referencia, no obligatoria)
    tolerancia_minutos  = Column(Integer, default=10, nullable=False)  # DEPRECADO: leer desde turno_horario

    empleados = relationship("Empleado", back_populates="turno")
    horarios  = relationship("TurnoHorario", back_populates="turno", cascade="all, delete-orphan")


class TurnoHorario(Base):
    __tablename__ = "turno_horario"

    id                  = Column(Integer, primary_key=True, index=True)
    turno_id            = Column(Integer, ForeignKey("turnos.id", ondelete="CASCADE"), nullable=False)
    dia_semana          = Column(SmallInteger, nullable=False)    # 0=lunes, 1=martes, ..., 4=viernes
    hora_entrada        = Column(Time, nullable=False)
    tolerancia_minutos  = Column(Integer, nullable=False)
    vigente_desde       = Column(Date, nullable=False)
    created_at          = Column(DateTime, server_default=func.now(), nullable=False)

    turno = relationship("Turno", back_populates="horarios")

    __table_args__ = (
        UniqueConstraint("turno_id", "dia_semana", "vigente_desde", name="uq_turno_horario_vigencia"),
    )


class Empleado(Base):
    __tablename__ = "empleados"

    id                  = Column(Integer, primary_key=True, index=True)
    employee_id         = Column(String, unique=True, index=True)   # código del biométrico
    nombre              = Column(String, nullable=False)
    departamento        = Column(String, nullable=True)
    turno_id            = Column(Integer, ForeignKey("turnos.id"), nullable=True)  # legacy
    activo              = Column(Boolean, default=True, nullable=False)
    hora_entrada        = Column(Time, nullable=True)          # turno individual (HH:MM)
    tolerancia_minutos  = Column(Integer, nullable=True)       # tolerancia individual

    turno      = relationship("Turno", back_populates="empleados")
    registros  = relationship("RegistroAsistencia", back_populates="empleado",
                              primaryjoin="Empleado.employee_id == foreign(RegistroAsistencia.empleado_id)")


class Festivo(Base):
    __tablename__ = "festivos"

    id          = Column(Integer, primary_key=True, index=True)
    fecha       = Column(Date, unique=True, nullable=False, index=True)
    descripcion = Column(String, nullable=False)
    fuente      = Column(String, default="holidays")   # 'holidays' o 'manual'


class RegistroAsistencia(Base):
    __tablename__ = "registros_asistencia"

    id              = Column(Integer, primary_key=True, index=True)
    empleado_id     = Column(String, index=True)        # employeeNoString del biométrico
    nombre_empleado = Column(String)
    fecha           = Column(Date, index=True)
    hora            = Column(Time)
    tipo_evento     = Column(String)
    evento_raw      = Column(String)                    # timestamp ISO raw del biométrico

    empleado = relationship(
        "Empleado",
        primaryjoin="foreign(RegistroAsistencia.empleado_id) == Empleado.employee_id",
        back_populates="registros",
        uselist=False,
        viewonly=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
#  Sedes y catálogo de biométricos
#
#  Lo que permite que el aparato deje de estar fijado en el código. Ver
#  docs/superpowers/specs/2026-11-10-plataforma-multibiometrico-design.md §8.1.
# ═══════════════════════════════════════════════════════════════════════════════
class Sede(Base):
    """Un sitio físico con su zona horaria. Toda empresa tiene al menos una.

    La zona horaria NO es decorativa: cuando un aparato no informa su desfase
    —el `ATTLOG` de ZKTeco da la hora del reloj del equipo, a secas— es esta
    la que completa el instante de la marcación (§7.5). Entra en el cálculo
    del día, así que una zona equivocada mete marcas en la fecha equivocada
    sin que nada falle.
    """
    __tablename__ = "sedes"

    id           = Column(Integer, primary_key=True, index=True)
    nombre       = Column(String, unique=True, nullable=False, index=True)
    direccion    = Column(String, nullable=True)
    zona_horaria = Column(String, nullable=False, default="America/Bogota",
                          server_default="America/Bogota")

    # La relación con `Dispositivo` la añade la Tarea 4, que crea esa tabla.


class CatalogoModelo(Base):
    """Qué marcas y modelos declara soportar el producto, y con qué respaldo.

    Es distinto del estado observado en `Dispositivo`: esto es lo que el
    producto promete, sembrado con él; aquello es lo que le pasó al aparato
    concreto de un cliente.

    El anti-objetivo que esta tabla existe para impedir: «prometer marcas no
    verificadas como si lo estuvieran». Por eso el estado es una taxonomía
    cerrada en la propia base de datos y el valor por defecto es el
    pesimista.
    """
    __tablename__ = "catalogo_modelos"

    id       = Column(Integer, primary_key=True, index=True)
    marca    = Column(String, nullable=False, index=True)
    # Clave del registro de adaptadores (`backend/adaptadores`): es lo que
    # une una fila del catálogo con el código que sabe hablar con el aparato.
    tipo     = Column(String, nullable=False, index=True)
    modelo   = Column(String, nullable=True)      # nulo = la fila habla de la marca
    firmware = Column(String, nullable=True)      # nulo = sin firmware concreto probado
    estado   = Column(String, nullable=False, default="sin_verificar",
                      server_default="sin_verificar")
    # Qué respalda el estado, o qué requisito arrastra la marca. Obligatorio
    # de facto para las filas verificadas: sin evidencia escrita, «verificado»
    # es una promesa sin dueño.
    notas    = Column(String, nullable=True)

    __table_args__ = (
        # Cuidado: PostgreSQL y SQLite tratan los NULL como distintos, así que
        # esta restricción NO impide dos filas de la misma marca con `modelo` y
        # `firmware` en nulo, que es la forma de las filas de la semilla. La
        # idempotencia de `init_catalogo` no descansa en ella, sino en buscar
        # antes de insertar. Lo que sí protege es el catálogo una vez que haya
        # modelos y firmwares concretos, tras la campaña de pruebas.
        UniqueConstraint("tipo", "modelo", "firmware",
                         name="uq_catalogo_tipo_modelo_firmware"),
        CheckConstraint(
            "estado IN ('verificado', 'en_pruebas', 'sin_verificar')",
            name="ck_catalogo_estado_conocido",
        ),
    )


class Configuracion(Base):
    __tablename__ = "configuracion"

    id    = Column(Integer, primary_key=True, index=True)
    clave = Column(String, unique=True, nullable=False, index=True)
    valor = Column(String, nullable=False)


class ConfiguracionCorreo(Base):
    __tablename__ = "configuracion_correo"

    id                 = Column(Integer, primary_key=True, index=True)
    host               = Column(String, nullable=False)
    puerto             = Column(Integer, nullable=False)
    usuario            = Column(String, nullable=False)
    password_encriptado = Column("password_encriptado", String, nullable=False)
    remitente_nombre   = Column(String, nullable=True)
    seguridad          = Column(String, nullable=False, default="starttls")  # none | starttls | ssl
    updated_by         = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    updated_at         = Column(DateTime, server_default=func.now(), nullable=False)

    updated_by_user = relationship("Usuario", foreign_keys=[updated_by])

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_configuracion_correo_una_sola_fila"),
    )


# ═══════════════════════════════════════════════════════════════════════════════
#  RBAC (Roles y Permisos)
# ═══════════════════════════════════════════════════════════════════════════════
class Permiso(Base):
    __tablename__ = "permisos"

    id          = Column(Integer, primary_key=True, index=True)
    nombre      = Column(String, unique=True, nullable=False, index=True)
    descripcion = Column(String, nullable=True)

    roles = relationship("Rol", secondary="rol_permiso", back_populates="permisos")


class Rol(Base):
    __tablename__ = "roles"

    id     = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, unique=True, nullable=False)

    permisos = relationship("Permiso", secondary="rol_permiso", back_populates="roles")
    usuarios = relationship("Usuario", back_populates="rol")


class RolPermiso(Base):
    __tablename__ = "rol_permiso"

    rol_id     = Column(Integer, ForeignKey("roles.id"), primary_key=True)
    permiso_id = Column(Integer, ForeignKey("permisos.id"), primary_key=True)


class Usuario(Base):
    __tablename__ = "usuarios"

    id           = Column(Integer, primary_key=True, index=True)
    username     = Column(String, unique=True, nullable=False, index=True)
    password_hash             = Column(String, nullable=False)
    rol_id                    = Column(Integer, ForeignKey("roles.id"), nullable=False)
    activo                    = Column(Boolean, default=True, nullable=False)
    requiere_cambio_password  = Column(Boolean, default=False, nullable=False)
    updated_by                = Column(Integer, nullable=True)  # id del admin que hizo el último cambio
    updated_at                = Column(DateTime, server_default=func.now(), nullable=False)

    rol = relationship("Rol", back_populates="usuarios")
