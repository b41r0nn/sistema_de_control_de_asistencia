"""
backend/extraccion_service.py
Extracción sobre N dispositivos, con el fallo de cada uno aislado.

Tarea 15 del plan 2026-11-10-plataforma-multibiometrico. Abre la Fase 4.

QUÉ RESUELVE
Hasta aquí la extracción era de UN aparato: `extractor_hikvision.main` leía la
configuración de la fila por defecto y extraía de ella. Si ese aparato no
respondía, la extracción entera se abortaba. Con varios dispositivos eso es
inaceptable: un biométrico apagado en una sede no puede impedir que se
extraigan los de las demás.

`extraer_todos` recorre los dispositivos activos, y el fallo de uno NO tumba
el lote: se captura, se reporta en el resumen, y se sigue con el siguiente.
Lo que un aparato sí entregó queda commiteado antes de pasar al próximo, así
que un fallo catastrófico tardío tampoco pierde lo ya guardado.

EL CAMINO NUEVO Y EL VIEJO
Este módulo es el camino de escritura NUEVO, el que usa el contrato de
adaptador: recibe `Marcacion` y `Descarte`, no dicts. El viejo
(`extractor_hikvision.save_to_db`, con su forma `Event Date`/`Card Holder`)
sigue existiendo, bypasseado, porque es lo que la suite de caracterización
fija. Las tres entradas de producción —backfill, scheduler y extracción
manual— pasan a usar `extraer_todos`.

DOS DEUDAS QUE SIGUEN DIFERIDAS, Y POR QUÉ
`RegistroAsistencia.dispositivo_id` sigue siendo nullable y
`identidad_service._resolver_sin_dispositivo` sigue existiendo. Mis propios
comentarios decían «retirar en la Tarea 15», pero retirarlas exige que NINGÚN
camino de escritura pueda dejar `dispositivo_id` en nulo, y `save_to_db` —el
camino heredado que la caracterización protege— lo deja. Este módulo nunca
escribe un nulo; pero mientras `save_to_db` exista, ponerlo NOT NULL rompería
la red de caracterización, y eso es una decisión aparte: retirar el camino
viejo. Las dos deudas vencen entonces, no aquí.
"""
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError

from .adaptadores import crear
from .adaptadores.base import TipoMarcacion
from .adaptadores.hikvision import DeviceUnavailableError
from .dispositivo_service import dispositivos_activos
from .models import Dispositivo, RegistroAsistencia

ZONA_POR_DEFECTO = "America/Bogota"


@dataclass
class ResumenExtraccion:
    """Lo que pasó en una extracción sobre varios aparatos.

    `fallidos` es la pieza que hace honesto el aislamiento: un aparato caído
    aparece aquí con su mensaje, y el llamador sabe que NO debe avanzar
    `ultima_extraccion`, para que el próximo intento reextraiga sus días. El
    dedup por `(dispositivo, código, fecha, hora)` hace barato reintentar sin
    duplicar lo que otros aparatos ya entregaron.
    """
    guardadas: int = 0
    descartadas: int = 0
    fallidos: dict = field(default_factory=dict)       # dispositivo_id -> mensaje
    por_dispositivo: dict = field(default_factory=dict)
    descartes: list = field(default_factory=list)      # objetos Descarte

    @property
    def hubo_fallos(self):
        return bool(self.fallidos)


def _zona_de(dispositivo):
    """La zona horaria de la sede del dispositivo.

    Es con la que se parte el instante de cada marcación en `fecha` y `hora`.
    Para el Hikvision de REDIHOS —aparato en -05:00, sede en America/Bogota—
    la conversión es un no-op y el resultado es idéntico, dígito a dígito, al
    del extractor viejo. Solo divergen cuando el desfase del aparato no
    coincide con el de su sede, que es el caso que la Tarea 17 detecta.
    """
    nombre = None
    sede = getattr(dispositivo, "sede", None)
    if sede is not None:
        nombre = getattr(sede, "zona_horaria", None)
    try:
        return ZoneInfo(nombre or ZONA_POR_DEFECTO)
    except Exception:
        return ZoneInfo(ZONA_POR_DEFECTO)


def guardar_resultado(db, dispositivo, resultado):
    """Persiste las marcaciones de un dispositivo. -> (guardadas, descartes).

    Guarda SOLO las que cuentan para asistencia (autenticación válida), igual
    que el extractor viejo, que con `include_all=False` solo persistía las
    marcas con nombre —y el nombre solo lo tenían las autenticaciones—. Meter
    una autenticación fallida en `registros_asistencia` sería peligroso: podría
    convertirse en la «primera marca del día» de alguien y falsear su
    tardanza, porque los informes no filtran por tipo de evento.

    Los descartes (hora ilegible, sin código) NO se guardan: se devuelven para
    que el llamador los informe. Es el cambio de §7.4.1: una marca que antes se
    guardaba con `fecha` NULL —inservible, nunca en un informe, ocupando un
    hueco de la restricción— ahora es un descarte informado.

    El `dispositivo_id` que se escribe es SIEMPRE real: este camino no puede
    dejarlo en nulo.
    """
    tz = _zona_de(dispositivo)
    guardadas = 0
    ultima_local = None

    for m in resultado.marcaciones:
        if m.tipo is not TipoMarcacion.AUTENTICACION_VALIDA:
            continue

        local = m.instante.astimezone(tz)
        fecha, hora = local.date(), local.time()
        codigo = m.codigo_en_equipo

        # Pre-chequeo para no ensuciar el log con un IntegrityError por cada
        # marca ya conocida; el SAVEPOINT de abajo es la red real.
        existe = db.query(RegistroAsistencia).filter(
            RegistroAsistencia.dispositivo_id == dispositivo.id,
            RegistroAsistencia.empleado_id == codigo,
            RegistroAsistencia.fecha == fecha,
            RegistroAsistencia.hora == hora,
        ).first()
        if existe:
            continue

        try:
            # SAVEPOINT por registro: si la restricción de unicidad rechaza
            # esta marca, se revierte SOLO ella y el resto del lote se
            # conserva. Un db.rollback() aquí tiraría todo lo ya insertado.
            with db.begin_nested():
                db.add(RegistroAsistencia(
                    dispositivo_id=dispositivo.id,
                    empleado_id=codigo,
                    # El nombre que informó el aparato, solo para la pantalla
                    # de reconciliación. El núcleo no lo mira para decidir.
                    nombre_empleado=m.nombre_reportado or "",
                    fecha=fecha,
                    hora=hora,
                    tipo_evento=m.crudo,
                    evento_raw=m.instante.isoformat(),
                ))
                db.flush()
            guardadas += 1
            if ultima_local is None or local > ultima_local:
                ultima_local = local
        except IntegrityError:
            pass

    if ultima_local is not None:
        # Se guarda la hora de pared local, sin zona, como el resto de la
        # tabla. Sirve para que la interfaz muestre «última marcación».
        dispositivo.ultima_marcacion = ultima_local.replace(tzinfo=None)

    return guardadas, list(resultado.descartes)


def extraer_todos(db, desde, hasta, progress_callback=None):
    """Extrae de todos los dispositivos activos, aislando el fallo de cada uno.

    Devuelve un `ResumenExtraccion`. Un dispositivo que no responde queda en
    `fallidos` y la extracción sigue; lo que otros aparatos entregaron se
    commitea antes de pasar al siguiente, así que nada de lo ya guardado se
    pierde si uno falla después.
    """
    resumen = ResumenExtraccion()

    # Se capturan los IDs primero y se refetchea cada aparato en su iteración.
    # Un `db.rollback()` tras el fallo de un dispositivo expira los objetos de
    # la sesión; sostener la lista de instancias a través de ese rollback daría
    # objetos muertos. Trabajar por ID evita arrastrar estado entre
    # dispositivos.
    ids = [d.id for d in dispositivos_activos(db)]
    _avisar(progress_callback,
            f"Extrayendo de {len(ids)} dispositivo(s) activo(s)...")

    for dispositivo_id in ids:
        d = db.get(Dispositivo, dispositivo_id)
        if d is None or not d.activo:
            continue
        nombre = d.nombre or d.direccion
        try:
            adaptador = crear(d)
        except Exception as e:
            # Un tipo sin adaptador no debe tumbar el lote; se reporta.
            resumen.fallidos[d.id] = f"sin adaptador: {e}"
            _avisar(progress_callback, f"{nombre}: sin adaptador ({e})")
            continue

        if not adaptador.capacidades().traer_marcaciones:
            # Un aparato de solo empuje no se consulta: entrega por su cuenta
            # a través de la pasarela (Hito 3). Se omite, no es un fallo.
            continue

        _avisar(progress_callback, f"Consultando {nombre}...")

        # Fase de red: aquí NO se ha escrito nada todavía. Un fallo de
        # conexión no deja nada que revertir, y por eso no se llama a
        # `db.rollback()`: hacerlo expiraría los objetos de la sesión y
        # tumbaría la iteración de los demás aparatos.
        try:
            resultado = adaptador.traer_marcaciones(desde, hasta)
        except DeviceUnavailableError as e:
            resumen.fallidos[d.id] = str(e)
            _avisar(progress_callback, f"{nombre} no disponible: {e}")
            continue
        except Exception as e:
            resumen.fallidos[d.id] = f"consulta: {e}"
            _avisar(progress_callback, f"{nombre}: error al consultar ({e})")
            continue

        # Fase de escritura: aquí sí puede quedar trabajo a medias, así que
        # un fallo revierte SOLO lo de este aparato. Lo de los anteriores ya
        # se commiteó.
        try:
            guardadas, descartes = guardar_resultado(db, d, resultado)
            db.commit()
        except Exception as e:
            db.rollback()
            resumen.fallidos[d.id] = f"guardado: {e}"
            _avisar(progress_callback, f"{nombre}: error al guardar ({e})")
            continue

        resumen.guardadas += guardadas
        resumen.descartadas += len(descartes)
        resumen.descartes.extend(descartes)
        resumen.por_dispositivo[d.id] = {
            "guardadas": guardadas, "descartes": len(descartes)}
        msg = f"{nombre}: {guardadas} marcaciones guardadas"
        if descartes:
            msg += f", {len(descartes)} descartes informados"
        _avisar(progress_callback, msg)

    return resumen


def extraer_rango(start_str, end_str, progress_callback=None):
    """Reemplazo de `extractor_hikvision.main` para las entradas de producción.

    Abre su propia sesión, extrae el rango de TODOS los dispositivos activos y,
    si alguno falló, levanta `DeviceUnavailableError`. Esto preserva la regla
    heredada: el llamador no debe avanzar `ultima_extraccion` si la extracción
    quedó incompleta, para que el próximo intento reextraiga los días del
    aparato caído. El dedup hace barato reintentar sin duplicar lo ya guardado.

    Devuelve el `ResumenExtraccion` cuando todo fue bien.
    """
    from .database import SessionLocal

    db = SessionLocal()
    try:
        resumen = extraer_todos(db, _a_fecha(start_str), _a_fecha(end_str),
                                progress_callback=progress_callback)
    finally:
        db.close()

    if resumen.descartadas:
        _avisar(progress_callback,
                f"{resumen.descartadas} marca(s) descartada(s) e informada(s).")

    if resumen.hubo_fallos:
        detalle = "; ".join(f"disp {i}: {m}" for i, m in resumen.fallidos.items())
        raise DeviceUnavailableError(
            f"{len(resumen.fallidos)} dispositivo(s) no completaron: {detalle}")

    return resumen


def _a_fecha(valor):
    if isinstance(valor, date):
        return valor
    return date.fromisoformat(str(valor)[:10])


def _avisar(cb, mensaje):
    print(f"[EXTRACCION] {mensaje}")
    if cb:
        cb(mensaje)
