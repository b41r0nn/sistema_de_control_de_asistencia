"""
backend/catalogo_service.py
Catálogo de marcas y modelos de biométrico que el producto declara soportar,
con el respaldo de cada declaración.

Sigue el patrón de `PERMISOS` + `init_rbac` de `backend/auth.py`: una lista
canónica en el código y una siembra idempotente que corre en cada arranque.
Cada marca que se conquiste en las fases 5 a 9 añade o actualiza su fila aquí,
y el despliegue siguiente la reconcilia sin migración nueva.

LA REGLA QUE ESTE MÓDULO EXISTE PARA SOSTENER
El anti-objetivo más caro del diseño es «prometer marcas no verificadas como
si lo estuvieran: un cliente que compra por una compatibilidad declarada y
descubre que su modelo no funciona es una devolución y una reputación
quemada». De ahí tres cosas:

1. `estado` solo admite `verificado`, `en_pruebas` o `sin_verificar`, y la
   restricción vive en la base de datos, no solo aquí.
2. Nada se marca `verificado` sin una prueba real que lo respalde, y el
   respaldo se escribe en `notas`.
3. La siembra **crea lo que falta y no reescribe lo que hay**: durante la
   campaña de pruebas el estado observado se toca desde la interfaz, y un
   reinicio no puede devolverlo atrás.
"""
from . import models

# Taxonomía cerrada. La matriz pública de la Fase 11 distingue estos tres y
# ningún otro: añadir un cuarto («compatible», «debería funcionar») es la
# forma más fácil de prometer lo que no se probó.
ESTADOS_COMPATIBILIDAD = ("verificado", "en_pruebas", "sin_verificar")

# Las siete vías en el orden de ataque del diseño (§6).
#
# `modelo` y `firmware` van en NULO a propósito: la fila habla de la marca y
# su protocolo, no de un equipo concreto. Declarar «Hikvision DS-K1T671
# verificado» sin haberlo comprobado sería prometer un modelo que nadie ha
# identificado. Los modelos concretos entran tras la campaña de pruebas, cada
# uno con su firmware.
CATALOGO_MODELOS = [
    {
        "marca": "Hikvision",
        "tipo": "hikvision",
        "modelo": None,
        "firmware": None,
        "estado": "verificado",
        "notas": (
            "ISAPI sobre HTTP, por consulta. Única integración probada contra "
            "un aparato real: el biométrico de REDIHOS, en explotación diaria "
            "desde hace meses. El modelo y el firmware concretos están sin "
            "identificar, así que la fila respalda la marca y el protocolo, "
            "no un equipo determinado."
        ),
    },
    {
        "marca": "ZKTeco",
        "tipo": "zkteco_push",
        "modelo": None,
        "firmware": None,
        "estado": "sin_verificar",
        "notas": (
            "ADMS por empuje: el aparato hace POST a /iclock/cdata, así que no "
            "necesita agente ni puertos abiertos. Es la candidata más fuerte y "
            "la marca más extendida en Latinoamérica. Sin especificación "
            "oficial completa y con variantes de ruta según firmware "
            "(/iclock/cdata.aspx en algunos modelos)."
        ),
    },
    {
        "marca": "ZKTeco",
        "tipo": "zkteco_pull",
        "modelo": None,
        "firmware": None,
        "estado": "sin_verificar",
        "notas": (
            "Protocolo propio sobre TCP/4370, vía la librería pyzk, que no es "
            "oficial sino ingeniería inversa de la comunidad. Su propia "
            "documentación advierte que la compatibilidad varía por modelo. "
            "Requiere agente en la red del cliente."
        ),
    },
    {
        "marca": "ESSL",
        "tipo": "essl",
        "modelo": None,
        "firmware": None,
        "estado": "sin_verificar",
        "notas": (
            "Equipos de base ZK: en principio responden al mismo protocolo del "
            "puerto 4370. Señal de alarma: varios integradores no hablan con el "
            "aparato, leen la base de datos SQL Server del software de ESSL, lo "
            "que sugiere que la vía por protocolo no les resultó fiable."
        ),
    },
    {
        "marca": "Dahua",
        "tipo": "dahua",
        "modelo": None,
        "firmware": None,
        "estado": "sin_verificar",
        "notas": (
            "API CGI sobre HTTP. Documentación pública pobre: hace falta el PDF "
            "oficial DAHUA_HTTP_API de la versión de firmware concreta. Es la "
            "que más investigación exige, pero no hay motivo para creerla "
            "inviable. Plazo de abandono: 2 días."
        ),
    },
    {
        "marca": "Suprema",
        "tipo": "suprema",
        "modelo": None,
        "firmware": None,
        "estado": "sin_verificar",
        "notas": (
            "REQUISITO DEL CLIENTE: la API REST la expone el servidor BioStar 2, "
            "no el aparato. Solo se soporta si el cliente ya tiene BioStar 2 "
            "instalado y licenciado. No se vende como compatibilidad general: "
            "sin él, venderlo implicaría venderle antes el software de otro "
            "fabricante."
        ),
    },
    {
        "marca": "Anviz",
        "tipo": "anviz",
        "modelo": None,
        "firmware": None,
        "estado": "sin_verificar",
        "notas": (
            "TRÁMITE PENDIENTE: la Local Web API envuelve su SDK, y la descarga "
            "del SDK está detrás de un registro de partner que no controla el "
            "equipo técnico. Si el trámite no prospera, la marca queda fuera, y "
            "eso no se resuelve programando."
        ),
    },
]


def init_catalogo(db) -> int:
    """Siembra el catálogo. Idempotente: se llama en cada arranque.

    Crea lo que falta y **no reescribe lo que ya existe**, ni el estado ni las
    notas. Durante la campaña de pruebas el estado se mueve desde la interfaz
    («en pruebas», «verificado») y un reinicio no puede devolverlo a «sin
    verificar».

    Devuelve cuántas filas se crearon, para que el arranque lo informe como
    hace `init_rbac`.
    """
    creados = 0
    for fila in CATALOGO_MODELOS:
        existe = (
            db.query(models.CatalogoModelo)
            .filter(
                models.CatalogoModelo.tipo == fila["tipo"],
                models.CatalogoModelo.modelo.is_(fila["modelo"])
                if fila["modelo"] is None
                else models.CatalogoModelo.modelo == fila["modelo"],
                models.CatalogoModelo.firmware.is_(fila["firmware"])
                if fila["firmware"] is None
                else models.CatalogoModelo.firmware == fila["firmware"],
            )
            .first()
        )
        if existe:
            continue
        db.add(models.CatalogoModelo(**fila))
        creados += 1
    db.commit()
    return creados
