"""
backend/adaptadores/__init__.py
Registro de adaptadores por tipo de biométrico.

Tarea 10 del plan 2026-11-10-plataforma-multibiometrico.

PARA QUÉ SIRVE EL REGISTRO
Es lo que permite que el núcleo no sepa de marcas. Recibe un
`Dispositivo.tipo` —la misma clave que usa `CatalogoModelo.tipo`— y devuelve
la clase que sabe hablar con ese aparato. Añadir una marca es registrar un
adaptador; no se toca el núcleo. Si el quinto adaptador exigiera modificar el
cálculo de tardanzas, la arquitectura habría fallado.
"""
from .base import (  # noqa: F401 - se reexportan a propósito
    PLAZO_POR_DEFECTO,
    AdaptadorBase,
    Capacidades,
    CapacidadNoSoportada,
    Descarte,
    Marcacion,
    ResultadoMarcaciones,
    ResultadoPrueba,
    TipoMarcacion,
)


class TipoDesconocido(Exception):
    """Ningún adaptador registrado atiende ese tipo de dispositivo."""


_REGISTRO = {}


def registrar(tipo, clase):
    """Asocia un tipo de dispositivo con su adaptador.

    Registrar dos veces la MISMA clase es inocuo: los módulos se importan más
    de una vez en una suite y en un `reload`.

    Registrar OTRA clase bajo un tipo ya tomado falla. Pisar un adaptador en
    silencio significaría extraer con el equivocado: las marcas entrarían mal
    traducidas y nadie sabría por qué.
    """
    if not (isinstance(clase, type) and issubclass(clase, AdaptadorBase)):
        raise TypeError(
            f"{clase!r} no es un AdaptadorBase. El registro existe para que "
            f"el núcleo pueda confiar en el contrato sin comprobarlo."
        )
    ya = _REGISTRO.get(tipo)
    if ya is not None and ya is not clase:
        raise ValueError(
            f"El tipo {tipo!r} ya está registrado por {ya.__name__}. "
            f"Pisarlo haría que se extrajera con el adaptador equivocado."
        )
    _REGISTRO[tipo] = clase
    return clase


def obtener(tipo):
    """La clase de adaptador para ese tipo.

    Falla en voz alta si no hay ninguna: un dispositivo con un tipo que nadie
    atiende es un error de configuración, y devolver None haría que el fallo
    apareciera más tarde y más lejos de su causa.
    """
    try:
        return _REGISTRO[tipo]
    except KeyError:
        conocidos = ", ".join(sorted(_REGISTRO)) or "ninguno"
        raise TipoDesconocido(
            f"No hay adaptador registrado para el tipo {tipo!r}. "
            f"Registrados: {conocidos}."
        ) from None


def tipos_registrados():
    """Los tipos que el producto sabe atender.

    Lo consume `GET /api/tipos-biometrico` (Tarea 12) para que la interfaz
    ofrezca solo lo que existe, con su estado de compatibilidad.
    """
    return sorted(_REGISTRO)


def crear(dispositivo, **kw):
    """El adaptador ya instanciado para un dispositivo concreto.

    Es el punto por el que entra la orquestación de la Tarea 15: recibe la
    fila y devuelve algo que cumple el contrato, sin saber de qué marca es.
    """
    return obtener(dispositivo.tipo)(dispositivo, **kw)


def capacidades_de(tipo):
    """Las capacidades declaradas por el adaptador de ese tipo.

    Se consulta sin instanciar porque son de la CLASE: la interfaz necesita
    saber qué dibujar antes de que exista ningún dispositivo de ese tipo.
    """
    return obtener(tipo).CAPACIDADES


# Los adaptadores se importan AQUÍ, al final y a propósito.
#
# Un registro que dependa de que alguien más importe el módulo es frágil:
# `tipos_registrados()` devolvería listas distintas según qué se hubiera
# importado antes, y la interfaz ofrecería unas marcas u otras según el orden
# de arranque. Importándolos aquí, pedir `backend.adaptadores` basta para que
# el registro esté completo.
#
# El import circular no es un problema: cuando se ejecuta esta línea,
# `registrar` ya está definido en este módulo a medio inicializar, que es todo
# lo que `hikvision` necesita de él.
from . import hikvision  # noqa: E402,F401
