"""
backend/adaptadores/base.py
El contrato que todo adaptador de biométrico cumple.

Tarea 10 del plan 2026-11-10-plataforma-multibiometrico. Abre la Fase 2.

LA DECISIÓN ESTRUCTURAL
Esto NO es una clase abstracta que se llama en proceso. Es un contrato que
tiene que poder VIAJAR: el mismo adaptador debe poder ejecutarse dentro del
servidor (cuando está en la misma red que el aparato) o dentro del agente
local (cuando no lo está), sin reescribirse. Por eso entradas, salidas,
errores y diagnóstico se definen como datos primitivos y serializables, y no
como objetos de Python con comportamiento.

El diseño es explícito sobre el coste de equivocarse aquí: «descubrir esto en
la Fase 7 obligaría a rehacer las fases 2, 3, 4, 6 y 8».

LAS TRES PROPIEDADES NO NEGOCIABLES (§7.1)
  1. Serializable y remota desde el primer día. Toda operación es idempotente
     y tiene plazo máximo.
  2. Capacidades declaradas. No todos los aparatos saben hacer lo mismo, y lo
     que un adaptador no declara NO se puede invocar.
  3. Taxonomía canónica cerrada, con el código del fabricante al lado.

DÓNDE ESTÁ LA FRONTERA
Traducir el vocabulario del fabricante a esta taxonomía es responsabilidad
del adaptador, SIEMPRE. El núcleo nunca mira `crudo` ni `nombre_reportado`
para decidir nada. Si un adaptador nuevo exigiera tocar el núcleo, la
arquitectura habría fallado: es el anti-objetivo declarado del diseño.
"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

# Plazo máximo por operación. El extractor de hoy usa 15 s por petición
# HTTP; se deja el mismo para no cambiar de conducta al mover el código
# detrás del contrato (Tarea 11).
PLAZO_POR_DEFECTO = 15


class TipoMarcacion(str, Enum):
    """Taxonomía canónica CERRADA de lo que un aparato puede informar.

    Hoy el criterio de «esto es asistencia y esto es ruido» vive dentro del
    código Hikvision y habla su vocabulario: `EVENT_MAP` con pares
    `(major, minor)` y `AUTH_MINORS = {38, 75, 104}`. Si cada adaptador
    inventara su propio criterio, el núcleo acabaría con condicionales por
    marca.

    Es `str` además de `Enum` para que serializar sea directo y el valor que
    cruza la red sea legible en un log.
    """
    AUTENTICACION_VALIDA = "autenticacion_valida"
    AUTENTICACION_FALLIDA = "autenticacion_fallida"
    EVENTO_SISTEMA = "evento_sistema"


@dataclass(frozen=True)
class Marcacion:
    """Una marca de asistencia, ya traducida al vocabulario del producto.

    `instante` es obligatorio y CON zona (§7.5). Si el aparato no reporta su
    desfase —el `ATTLOG` de ZKTeco da la hora del reloj del equipo, a secas—
    el adaptador la completa con la zona horaria de la SEDE del dispositivo.
    Un instante ingenuo es un error de programación del adaptador, no un
    dato, y se rechaza al construir: más tarde ya no se sabría de dónde vino.

    `nombre_reportado` es opcional y tiene el mismo estatuto que `crudo`: el
    núcleo NUNCA lo mira para decidir. Existe solo para que la reconciliación
    humana de §8.3 sea usable —mostrar «el código 9999, al que el aparato
    llama Ana Pérez» es mucho mejor que mostrar solo el código— y ninguna
    consulta del núcleo filtra, agrupa ni une por él. Si una lo hiciera, la
    identidad habría vuelto a resolverse por cadenas.
    """
    codigo_en_equipo: str
    instante: datetime
    tipo: TipoMarcacion
    crudo: str = ""
    nombre_reportado: str = None

    def __post_init__(self):
        if not self.codigo_en_equipo:
            raise ValueError(
                "Una marcación sin código no se puede atribuir a nadie: "
                "eso es un Descarte, no una Marcacion."
            )
        if not isinstance(self.instante, datetime):
            raise TypeError(
                f"`instante` tiene que ser un datetime, no {type(self.instante).__name__}"
            )
        if self.instante.tzinfo is None or self.instante.utcoffset() is None:
            raise ValueError(
                "`instante` tiene que llevar zona horaria. Si el aparato no "
                "la reporta, completala con la zona de la sede del "
                "dispositivo (diseño §7.5): sin ella, la marca puede caer en "
                "el día equivocado sin que nada falle."
            )
        if not isinstance(self.tipo, TipoMarcacion):
            raise TypeError("`tipo` tiene que ser un TipoMarcacion")

    @property
    def cuenta_para_asistencia(self):
        """Solo las autenticaciones válidas entran en el cálculo (§7.4).

        Vive en el contrato y no en cada adaptador para que la regla se
        escriba una vez. El resto se guarda para diagnóstico y no se cuenta.
        """
        return self.tipo is TipoMarcacion.AUTENTICACION_VALIDA

    def a_dict(self):
        return {
            "codigo_en_equipo": self.codigo_en_equipo,
            # ISO 8601 con desfase explícito: lo que sobrevive a JSON y a la
            # red sin perder la zona.
            "instante": self.instante.isoformat(),
            "tipo": self.tipo.value,
            "crudo": self.crudo,
            "nombre_reportado": self.nombre_reportado,
        }

    @classmethod
    def desde_dict(cls, d):
        return cls(
            codigo_en_equipo=d["codigo_en_equipo"],
            instante=datetime.fromisoformat(d["instante"]),
            tipo=TipoMarcacion(d["tipo"]),
            crudo=d.get("crudo", ""),
            nombre_reportado=d.get("nombre_reportado"),
        )


@dataclass(frozen=True)
class Descarte:
    """Un evento que NO se pudo convertir en `Marcacion`, con el motivo.

    §7.4.1. El caso que lo motiva: una marca cuya hora el aparato informa
    ilegible. `instante` es obligatorio, así que no puede cruzar el contrato,
    y el adaptador no inventa una hora ni devuelve una marcación a medias.

    Hoy esa marca se guarda con `fecha` y `hora` en NULL, y esa fila no sirve
    para nada: no se asigna a ningún día, nunca sale en un informe y ocupa un
    hueco en la restricción de unicidad. Es una pérdida silenciosa disfrazada
    de registro guardado. Como descarte, se informa por el mismo canal que la
    alerta de extracción incompleta.

    El motivo es obligatorio: un descarte sin motivo es una pérdida
    silenciosa con otro nombre, que aparece en un contador y no dice qué
    arreglar.
    """
    crudo: str
    motivo: str

    def __post_init__(self):
        if not self.motivo:
            raise ValueError(
                "Un descarte sin motivo no se puede diagnosticar. Decí por "
                "qué el evento no pudo convertirse en marcación."
            )

    def a_dict(self):
        return {"crudo": self.crudo, "motivo": self.motivo}

    @classmethod
    def desde_dict(cls, d):
        return cls(crudo=d.get("crudo", ""), motivo=d["motivo"])


@dataclass(frozen=True)
class ResultadoMarcaciones:
    """Lo que devuelve `traer_marcaciones`: lo que entró y lo que no.

    Van juntos a propósito. Quien recibe el lote tiene que ver en el mismo
    sitio las marcaciones y los descartes; devolver solo las marcaciones
    haría invisible la pérdida.

    Un resultado vacío es válido y NO es un error: un domingo sin marcaciones
    no es un aparato caído. Confundir las dos cosas es justo lo que
    `DeviceUnavailableError` existe para evitar.
    """
    marcaciones: tuple = field(default_factory=tuple)
    descartes: tuple = field(default_factory=tuple)

    def __post_init__(self):
        # Se normaliza a lista para que la igualdad no dependa de si quien
        # construyó el resultado usó lista o tupla. `frozen` impide la
        # asignación directa.
        object.__setattr__(self, "marcaciones", list(self.marcaciones))
        object.__setattr__(self, "descartes", list(self.descartes))

    def a_dict(self):
        return {
            "marcaciones": [m.a_dict() for m in self.marcaciones],
            "descartes": [d.a_dict() for d in self.descartes],
        }

    @classmethod
    def desde_dict(cls, d):
        return cls(
            marcaciones=[Marcacion.desde_dict(m) for m in d.get("marcaciones", [])],
            descartes=[Descarte.desde_dict(x) for x in d.get("descartes", [])],
        )


@dataclass(frozen=True)
class Capacidades:
    """Qué sabe hacer un adaptador.

    No todos los aparatos saben lo mismo. Un ZKTeco por empuje manda lo que
    quiere cuando quiere, así que NO se le puede preguntar: no puede listar
    empleados ni probar conexión bajo demanda. La interfaz de Administración
    dibuja solo lo que aplica (Tarea 14), y en un aparato de solo empuje los
    empleados se dan de alta por reconciliación (§8.3), no por descarga.

    Todo en falso por defecto: el valor seguro es el pesimista. Un adaptador
    nuevo que olvide declarar sus capacidades no finge saber hacer cosas que
    no ha implementado.
    """
    probar_conexion: bool = False
    listar_empleados: bool = False
    traer_marcaciones: bool = False
    recibir_empuje: bool = False

    def a_dict(self):
        return {
            "probar_conexion": self.probar_conexion,
            "listar_empleados": self.listar_empleados,
            "traer_marcaciones": self.traer_marcaciones,
            "recibir_empuje": self.recibir_empuje,
        }

    @classmethod
    def desde_dict(cls, d):
        return cls(
            probar_conexion=bool(d.get("probar_conexion", False)),
            listar_empleados=bool(d.get("listar_empleados", False)),
            traer_marcaciones=bool(d.get("traer_marcaciones", False)),
            recibir_empuje=bool(d.get("recibir_empuje", False)),
        )


@dataclass(frozen=True)
class ResultadoPrueba:
    """El resultado de una prueba de conexión, y la base del diagnóstico.

    `detalles` lleva lo que sirve para diagnosticar —firmware, latencia,
    código de error— y NUNCA credenciales. El informe descargable de la
    Tarea 13 se construye con esto, y el diseño es explícito: «que una
    credencial de biométrico aparezca en un log, un informe o un volcado» es
    un anti-objetivo.

    El mensaje es obligatorio: un fallo sin mensaje no se puede diagnosticar.
    """
    ok: bool
    mensaje: str
    detalles: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.mensaje:
            raise ValueError(
                "Un resultado de prueba sin mensaje no se puede diagnosticar."
            )

    def a_dict(self):
        return {"ok": self.ok, "mensaje": self.mensaje,
                "detalles": dict(self.detalles)}

    @classmethod
    def desde_dict(cls, d):
        return cls(ok=bool(d["ok"]), mensaje=d["mensaje"],
                   detalles=dict(d.get("detalles", {})))


class CapacidadNoSoportada(Exception):
    """Se invocó algo que el adaptador no declara saber hacer."""


class AdaptadorBase:
    """Lo que todo adaptador implementa.

    CÓMO SE ESCRIBE UN ADAPTADOR
    Se declara `TIPO`, se declara `CAPACIDADES`, y se implementa el método
    privado de cada capacidad declarada: `_probar_conexion`,
    `_listar_empleados`, `_traer_marcaciones`, `_recibir_empuje`.

    Los métodos PÚBLICOS los pone esta clase y comprueban la capacidad antes
    de delegar. Esa indirección es el punto: las capacidades no son una pista
    para la interfaz, son el contrato. Si solo sirvieran para ocultar un
    botón, cualquier código podría llamar al método y recibir basura o una
    excepción de red confusa.

    Y declarar sin implementar se detecta al DEFINIR la clase, no en
    producción: lo contrario sería lo peor de los dos mundos, con la interfaz
    dibujando un botón que falla al pulsarlo.

    SOLO LECTURA FRENTE AL APARATO (R9)
    Ningún adaptador enrola, modifica ni borra usuarios, plantillas o
    configuración en el biométrico. La única excepción admitida es responder
    a `/iclock/getrequest` en ZKTeco con lo mínimo para que el equipo siga
    entregando marcaciones. Esto reduce la superficie de cada adaptador y
    elimina el riesgo de dejar inservible el aparato de un cliente.
    """

    TIPO = None
    CAPACIDADES = Capacidades()

    # Nombre de capacidad → método privado que la implementa.
    _METODOS = {
        "probar_conexion": "_probar_conexion",
        "listar_empleados": "_listar_empleados",
        "traer_marcaciones": "_traer_marcaciones",
        "recibir_empuje": "_recibir_empuje",
    }

    def __init_subclass__(cls, **kw):
        """Comprueba al definir la clase que lo declarado está implementado."""
        super().__init_subclass__(**kw)
        caps = cls.CAPACIDADES
        faltan = [
            nombre for nombre, metodo in cls._METODOS.items()
            if getattr(caps, nombre, False) and not callable(getattr(cls, metodo, None))
        ]
        if faltan:
            raise TypeError(
                f"{cls.__name__} declara las capacidades {', '.join(faltan)} "
                f"pero no implementa "
                f"{', '.join(cls._METODOS[n] for n in faltan)}. Declarar sin "
                f"implementar dibuja un botón que falla al pulsarlo."
            )

    def __init__(self, dispositivo, plazo_segundos=PLAZO_POR_DEFECTO):
        """`dispositivo` es la fila de `Dispositivo` con su configuración.

        La configuración se resuelve POR DISPOSITIVO y en tiempo de
        ejecución, nunca como constante de módulo: eso es lo que
        `device_config.py` hacía y lo que la Tarea 11 borra.
        """
        self.dispositivo = dispositivo
        self.plazo_segundos = plazo_segundos

    # ── Métodos públicos: comprueban la capacidad y delegan ──────────────────

    def capacidades(self):
        return self.CAPACIDADES

    def _exigir(self, capacidad):
        if not getattr(self.CAPACIDADES, capacidad, False):
            raise CapacidadNoSoportada(
                f"El adaptador {type(self).__name__} (tipo {self.TIPO!r}) no "
                f"declara la capacidad {capacidad!r}."
            )

    def probar_conexion(self):
        """-> ResultadoPrueba. Idempotente: no cambia nada en el aparato."""
        self._exigir("probar_conexion")
        return self._probar_conexion()

    def listar_empleados(self):
        """-> lista de dicts con al menos `codigo` y `nombre`.

        Solo lectura: enumera a quién hay enrolado, no enrola a nadie.
        """
        self._exigir("listar_empleados")
        return self._listar_empleados()

    def traer_marcaciones(self, desde, hasta):
        """-> ResultadoMarcaciones. Idempotente: pedir el mismo rango dos
        veces devuelve lo mismo y no consume nada en el aparato."""
        self._exigir("traer_marcaciones")
        return self._traer_marcaciones(desde, hasta)

    def recibir_empuje(self, carga):
        """-> ResultadoMarcaciones, a partir de lo que el aparato empujó."""
        self._exigir("recibir_empuje")
        return self._recibir_empuje(carga)
