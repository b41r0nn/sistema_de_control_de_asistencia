from sqlalchemy import (
    Column, Integer, SmallInteger, String, Date, DateTime, Time, Boolean, ForeignKey, UniqueConstraint, CheckConstraint
)
from sqlalchemy import text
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
    credenciales = relationship("EmpleadoCredencial", back_populates="empleado",
                                cascade="all, delete-orphan")


class EmpleadoCredencial(Base):
    """El código con el que una persona se identifica en UN aparato concreto.

    Es la pieza que separa la identidad de la persona del identificador que le
    dio un equipo. Hoy ese identificador vive en `Empleado.employee_id`, como
    si fuera un atributo de la persona, y la resolución se hace por igualdad
    de cadenas (`primaryjoin` de `Empleado.registros`). Con dos aparatos eso
    se rompe de la peor forma: en silencio, mezclando a dos personas que
    comparten código en equipos distintos.

    La unicidad es por `(dispositivo_id, codigo_en_equipo)` y NO por el
    código: el 1001 del aparato A y el 1001 del aparato B son dos credenciales
    legítimas y distintas.

    Una persona es UNA fila de `Empleado` con una credencial por dispositivo
    (§8.2). Lo contrario —un empleado por aparato— convertiría a quien marca
    en dos sedes en dos empleados y haría imposible la Fase 4.
    """
    __tablename__ = "empleado_credenciales"

    id              = Column(Integer, primary_key=True, index=True)
    empleado_id     = Column(Integer,
                             ForeignKey("empleados.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    dispositivo_id  = Column(Integer, ForeignKey("dispositivos.id"),
                             nullable=False, index=True)
    codigo_en_equipo = Column(String, nullable=False, index=True)

    empleado    = relationship("Empleado", back_populates="credenciales")
    dispositivo = relationship("Dispositivo")

    __table_args__ = (
        UniqueConstraint("dispositivo_id", "codigo_en_equipo",
                         name="uq_credencial_dispositivo_codigo"),
    )

    def __repr__(self):
        return (f"<EmpleadoCredencial empleado={self.empleado_id} "
                f"dispositivo={self.dispositivo_id} "
                f"codigo={self.codigo_en_equipo!r}>")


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

    # De qué aparato vino la marca. Sin esto, dos empleados con el mismo
    # identificador en equipos distintos se mezclarían sin aviso.
    #
    # NULLABLE a propósito. El camino de producción (extraccion_service, desde
    # la Tarea 15) escribe SIEMPRE un dispositivo_id real. Sigue nullable solo
    # porque el camino heredado `extractor_hikvision.save_to_db` -que la suite
    # de caracterización protege- aún puede escribir nulo. Pasa a NOT NULL
    # cuando se retire ese camino viejo, que es una decisión aparte: hacerlo
    # ahora rompería la red de caracterización.
    dispositivo_id  = Column(Integer,
                             ForeignKey("dispositivos.id",
                                        name="fk_registros_asistencia_dispositivo"),
                             nullable=True, index=True)

    dispositivo = relationship("Dispositivo")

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

    dispositivos = relationship("Dispositivo", back_populates="sede")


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


class Dispositivo(Base):
    """Un biométrico concreto de un cliente concreto.

    Es la fila que sustituye a `backend/device_config.py`, donde hoy la
    dirección y las credenciales viven como constantes de módulo leídas al
    importar: un solo aparato, fijado al arrancar el proceso.

    LA CONTRASEÑA
    `password` es una propiedad, no una columna: cifra al asignar y descifra
    al leer, sobre el `crypto_service` que ya protege la configuración de
    correo. Lo que se persiste es un token Fernet en `password_cifrada`. El
    `__repr__` está escrito a mano para que ni la contraseña ni el token
    acaben en un log o en un traceback.

    EL NÚMERO DE SERIE
    Es el ancla de la unicidad de los registros (§8.4): borrar un dispositivo
    y volver a crearlo con la misma serie debe reutilizar la fila, para no
    duplicar el histórico en la siguiente extracción. Esa reutilización la
    implementa la Tarea 8; aquí solo se garantiza que la serie sea única.
    Admite nulo porque la serie se conoce cuando se habla con el aparato, no
    cuando se teclea su IP, y varios dispositivos recién dados de alta pueden
    convivir sin identificar.
    """
    __tablename__ = "dispositivos"

    id        = Column(Integer, primary_key=True, index=True)
    sede_id   = Column(Integer, ForeignKey("sedes.id"), nullable=False, index=True)
    # Clave del registro de adaptadores, la misma de `CatalogoModelo.tipo`.
    tipo      = Column(String, nullable=False, index=True)
    # Etiqueta legible para la interfaz y para los informes de fallo de la
    # Tarea 15: una IP es un mal nombre en algo que lee un administrador.
    nombre    = Column(String, nullable=True)
    direccion = Column(String, nullable=False)
    puerto    = Column(Integer, nullable=False, default=80, server_default="80")
    usuario   = Column(String, nullable=True)
    # Token Fernet. Nunca la contraseña. Se escribe por la propiedad
    # `password`, no directamente.
    password_cifrada = Column(String, nullable=True)
    numero_serie     = Column(String, unique=True, nullable=True, index=True)

    # Estado OBSERVADO en este aparato, distinto del que el producto declara
    # en `CatalogoModelo` para su marca. Misma taxonomía cerrada, mismo valor
    # por defecto pesimista.
    estado_compatibilidad = Column(String, nullable=False, default="sin_verificar",
                                   server_default="sin_verificar")
    # Borrado lógico: los registros de asistencia referencian el dispositivo,
    # así que nunca se borra físicamente (Tarea 8).
    # `text("true")` y no "1": PostgreSQL rechaza un entero como default de
    # una columna booleana, y SQLite entiende el literal TRUE igual.
    activo = Column(Boolean, nullable=False, default=True,
                    server_default=text("true"))

    ultima_marcacion = Column(DateTime, nullable=True)
    # Los tres juntos son el «resultado de la última prueba de conexión» de
    # §8.1. Separados porque en nulo significan «sin probar», que no es lo
    # mismo que «probado y falló».
    ultima_prueba_en       = Column(DateTime, nullable=True)
    ultima_prueba_ok       = Column(Boolean, nullable=True)
    ultima_prueba_mensaje  = Column(String, nullable=True)

    sede = relationship("Sede", back_populates="dispositivos")

    __table_args__ = (
        CheckConstraint(
            "estado_compatibilidad IN ('verificado', 'en_pruebas', 'sin_verificar')",
            name="ck_dispositivo_estado_conocido",
        ),
    )

    @property
    def password(self):
        """La contraseña en claro, o None si el dispositivo no tiene.

        Un ZKTeco por empuje no necesita credenciales: es el aparato el que
        llama. Leerla de un dispositivo sin contraseña devuelve None en vez de
        reventar.
        """
        if not self.password_cifrada:
            return None
        # Import diferido a propósito: `crypto_service` falla al importar si
        # falta FERNET_KEY (fail-loud, y está bien que lo haga). Importarlo
        # arriba haría que `models.py` —que importa Alembic— exigiera la clave
        # solo para describir el esquema.
        from .crypto_service import desencriptar
        return desencriptar(self.password_cifrada)

    @password.setter
    def password(self, valor):
        """Cifra al asignar. Un valor vacío o nulo deja la columna en nulo.

        Cifrar la cadena vacía produciría un token válido, y entonces la
        interfaz mostraría «tiene contraseña configurada» sobre nada.
        """
        if not valor:
            self.password_cifrada = None
        else:
            from .crypto_service import encriptar   # diferido, ver el getter
            self.password_cifrada = encriptar(valor)

    def __repr__(self):
        """Escrito a mano, y no por comodidad: el `repr` acaba en los logs y
        en cada traceback. Lleva lo que sirve para depurar y nada más. Ni la
        contraseña ni el token cifrado, que no es secreto pero ensucia el log
        y no ayuda a nadie.
        """
        return (
            f"<Dispositivo id={self.id} tipo={self.tipo!r} "
            f"direccion={self.direccion!r} serie={self.numero_serie!r} "
            f"activo={self.activo}>"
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
