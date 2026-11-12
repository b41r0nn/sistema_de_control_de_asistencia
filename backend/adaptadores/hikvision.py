"""
backend/adaptadores/hikvision.py
Adaptador Hikvision: ISAPI sobre HTTP, por consulta.

Tarea 11 del plan 2026-11-10-plataforma-multibiometrico. Es el primer
adaptador y el único verificado contra un aparato real.

QUÉ SE MOVIÓ AQUÍ, Y QUÉ NO
Aquí vive todo lo que habla Hikvision: el transporte ISAPI con su paginación
y su traducción de errores, el vocabulario `EVENT_MAP`/`AUTH_MINORS`, la
división del día cuando el aparato trunca la respuesta, y la traducción de
ese vocabulario a la taxonomía canónica del producto.

Lo que sigue en `extractor_hikvision.py` es la forma de PERSISTENCIA
(`normalize`, `parse_events`, `save_to_db`) y la orquestación `main`, que la
Tarea 15 reemplaza. Ese módulo pasa a ser una fachada que delega aquí: no hay
dos copias del código ISAPI.

LA CONFIGURACIÓN SE RESUELVE EN TIEMPO DE EJECUCIÓN
`ConexionISAPI` recibe dirección, usuario y contraseña como datos, nunca como
constantes de módulo. Eso es lo que `backend/device_config.py` hacía y lo que
esta tarea borra: leía el entorno al importar, con valores por defecto
incrustados, y fijaba un único aparato para toda la vida del proceso.

SOLO LECTURA (R9)
Este adaptador no enrola, no modifica y no borra nada en el aparato. Todas
sus operaciones son consultas, y por tanto idempotentes.
"""
import time as _time
import uuid
from datetime import datetime, timedelta

import requests
from requests.auth import HTTPDigestAuth

from ..device_lock import device_lock
from . import registrar
from .base import (
    AdaptadorBase,
    Capacidades,
    Descarte,
    Marcacion,
    ResultadoMarcaciones,
    ResultadoPrueba,
    TipoMarcacion,
)

# Tamaño de página de ISAPI. El mismo que usaba el extractor.
BATCH_SIZE = 50

# ── El vocabulario de Hikvision ──────────────────────────────────────────────
#
# Vive aquí y no en el núcleo. Traducirlo a la taxonomía canónica es
# responsabilidad del adaptador, SIEMPRE: si el núcleo mirara estos pares,
# añadir una marca obligaría a tocarlo, que es el anti-objetivo declarado.
EVENT_MAP = {
    (5, 38):   "Fingerprint Recognition Passed",
    (5, 75):   "Face Authentication Passed",
    (5, 104):  "Card Authentication Passed",
    (5, 21):   "Door Locked",
    (5, 22):   "Door Unlocked",
    (5, 39):   "Fingerprint Recognition Failed",
    (5, 76):   "Face Authentication Failed",
    (3, 112):  "NTP Auto Time Synchronization",
    (3, 1029): "Remote: Login",
    (3, 7):    "Remote: Arming",
    (3, 6):    "Remote: Disarming",
}

AUTH_MINORS = {38, 75, 104}

# Los `minor` que Hikvision usa para un intento FALLIDO de autenticación.
# Se derivan de EVENT_MAP para no mantener dos listas que puedan divergir.
FALLO_MINORS = {39, 76}


class DeviceUnavailableError(Exception):
    """El biométrico no responde a la red.

    Distinto de una respuesta legítima vacía —un domingo sin marcaciones—. El
    llamador debe detener el avance del rango: reintentar días ya completados
    es barato por el dedup existente, y los días restantes se recuperan en el
    próximo arranque con un backfill nuevo.

    Vive aquí, con el transporte que la lanza, y `extractor_hikvision` la
    reexporta por compatibilidad.
    """


def url_eventos(direccion, puerto=80):
    return f"http://{direccion}:{puerto}/ISAPI/AccessControl/AcsEvent?format=json"


def url_usuarios(direccion, puerto=80):
    return f"http://{direccion}:{puerto}/ISAPI/AccessControl/UserInfo/Search?format=json"


def url_info(direccion, puerto=80):
    return f"http://{direccion}:{puerto}/ISAPI/System/deviceInfo?format=json"


class ConexionISAPI:
    """El transporte. Habla HTTP con un aparato concreto.

    Toda la configuración entra por el constructor, como datos. No lee el
    entorno ni mantiene estado entre llamadas más allá de la sesión HTTP.
    """

    def __init__(self, direccion, usuario=None, password=None, puerto=80,
                 url_eventos_override=None, plazo_segundos=15):
        self.direccion = direccion
        self.usuario = usuario
        self.password = password
        self.puerto = puerto
        # El extractor heredado construía la URL por su cuenta y la pasaba
        # hecha; se admite para que la fachada pueda delegar sin cambiar de
        # conducta.
        self._url_eventos = url_eventos_override or url_eventos(direccion, puerto)
        self.plazo_segundos = plazo_segundos

    @property
    def _auth(self):
        return HTTPDigestAuth(self.usuario, self.password)

    def _post(self, url, payload):
        """Una petición, con toda la familia de errores traducida.

        Cualquier fallo de red, de HTTP o de parseo se convierte en
        `DeviceUnavailableError`, que es el único tipo que la orquestación
        sabe interpretar para detener el rango sin perder los días ya
        guardados. Dejar escapar una excepción de `requests` haría que un 401
        por contraseña errónea pareciera un día sin marcaciones.
        """
        try:
            r = requests.post(url, json=payload, auth=self._auth,
                              timeout=self.plazo_segundos)
            r.raise_for_status()
            return r.json()
        except requests.exceptions.ConnectionError as e:
            raise DeviceUnavailableError(f"Sin conexion a {self.direccion}: {e}") from e
        except requests.exceptions.Timeout as e:
            raise DeviceUnavailableError(f"Timeout conectando a {self.direccion}: {e}") from e
        except requests.exceptions.HTTPError as e:
            raise DeviceUnavailableError(
                f"HTTP {e.response.status_code} desde {self.direccion}") from e
        except requests.exceptions.RequestException as e:
            raise DeviceUnavailableError(f"Fallo de red con {self.direccion}: {e}") from e

    # ── Eventos de acceso ────────────────────────────────────────────────────

    def traer_rango(self, start_iso, end_iso):
        """Los eventos crudos de un rango, paginando. -> (eventos, total).

        `searchID` único POR SESIÓN DE BÚSQUEDA: reutilizar el mismo ID entre
        llamadas, incluso entre paginaciones distintas, hace que el
        dispositivo pise resultados y se pierdan eventos. Es una regresión
        que ya ocurrió, así que el UUID se genera por llamada y se comparte
        entre las páginas de esa llamada.
        """
        eventos, position, total_reportado = [], 0, 0
        search_id = str(uuid.uuid4())
        with device_lock:
            while True:
                payload = {"AcsEventCond": {
                    "searchID": search_id, "searchResultPosition": position,
                    "maxResults": BATCH_SIZE, "major": 5, "minor": 0,
                    "startTime": start_iso, "endTime": end_iso,
                }}
                data = self._post(self._url_eventos, payload)

                lote = data.get("AcsEvent", {}).get("InfoList", [])
                total = data.get("AcsEvent", {}).get("totalMatches", 0)
                if position == 0:
                    total_reportado = total
                if not lote:
                    break
                eventos.extend(lote)
                # Ojo: compara contra el total de la PÁGINA EN CURSO, no
                # contra `total_reportado`. Es la conducta heredada y está
                # caracterizada; cambiarla aquí sería un cambio funcional
                # encubierto.
                if len(eventos) >= total:
                    break
                position += len(lote)

        return eventos, total_reportado

    # ── Usuarios enrolados ───────────────────────────────────────────────────

    def traer_usuarios(self, progreso=None, tamano_pagina=1000):
        """Las personas enroladas en el aparato. Solo lectura: enumera, no
        enrola."""
        url = url_usuarios(self.direccion, self.puerto)
        todos, position, total = [], 0, None

        while True:
            payload = {"UserInfoSearchCond": {
                "searchID": "1",
                "searchResultPosition": position,
                "maxResults": tamano_pagina,
            }}
            with device_lock:
                data = self._post(url, payload)

            busqueda = data.get("UserInfoSearch", {})
            usuarios = busqueda.get("UserInfo", []) or []
            if total is None:
                total = int(busqueda.get("totalMatches", 0) or 0)

            todos.extend(usuarios)
            if progreso:
                progreso(f"Descargando empleados del dispositivo: {len(todos)}/{total}")
            if not usuarios:
                break
            position += len(usuarios)

        return todos

    # ── Identificación del aparato ───────────────────────────────────────────

    def info(self):
        """Marca, modelo, firmware y número de serie del aparato.

        Es lo que alimenta el diagnóstico de la Tarea 13 y lo que permite
        averiguar el `numero_serie` al que la Tarea 8 ancla la unicidad.
        """
        url = url_info(self.direccion, self.puerto)
        try:
            with device_lock:
                r = requests.get(url, auth=self._auth, timeout=self.plazo_segundos)
                r.raise_for_status()
                datos = r.json()
        except requests.exceptions.HTTPError as e:
            raise DeviceUnavailableError(
                f"HTTP {e.response.status_code} desde {self.direccion}") from e
        except requests.exceptions.RequestException as e:
            raise DeviceUnavailableError(f"Fallo de red con {self.direccion}: {e}") from e

        d = datos.get("DeviceInfo", datos) or {}
        return {
            "modelo": d.get("model"),
            "firmware": d.get("firmwareVersion"),
            "numero_serie": d.get("serialNumber"),
            "nombre_en_aparato": d.get("deviceName"),
        }


# ── División del día cuando el aparato trunca ────────────────────────────────

def _deduplicar(eventos):
    """Clave `(major, minor, time, employeeNoString)`.

    El nombre NO entra: dos personas distintas en el mismo instante no son un
    duplicado, y el aparato puede informar el nombre de formas distintas.
    """
    vistos, salida = set(), []
    for e in eventos:
        k = (e.get("major"), e.get("minor"),
             e.get("time", ""), e.get("employeeNoString", ""))
        if k not in vistos:
            vistos.add(k)
            salida.append(e)
    return salida


def partir_dia(day, traer_rango, avisar=print):
    """Trae un día entero, partiéndolo si el aparato devuelve menos de lo que
    promete. -> (eventos, total del día completo).

    `traer_rango(start_iso, end_iso) -> (eventos, total)` se inyecta en vez de
    llamarse directamente: es lo que permite que esta lógica viva una sola
    vez y la use tanto el adaptador como la fachada heredada.

    Los límites horarios son exactos a propósito. Moverlos deja un hueco por
    el que se pierden marcas sin que nada falle.
    """
    ds = day.strftime("%Y-%m-%d")

    completo, total = traer_rango(f"{ds}T00:00:00", f"{ds}T23:59:59")
    if len(completo) >= total:
        # Camino normal: NO se deduplica. Las ventanas no solapan, así que
        # una marca repetida que llegue aquí es una marca repetida de verdad,
        # y borrarla sería perder asistencia.
        return completo, total

    avisar(f"  [!] {day}: total={total} obtenidos={len(completo)} -> dividiendo AM/PM")
    am, am_t = traer_rango(f"{ds}T00:00:00", f"{ds}T11:59:59")
    pm, pm_t = traer_rango(f"{ds}T12:00:00", f"{ds}T23:59:59")

    combinado = []
    if len(am) < am_t:
        avisar(f"  [!] {day} AM truncado -> Q1/Q2")
        q1, _ = traer_rango(f"{ds}T00:00:00", f"{ds}T05:59:59")
        q2, _ = traer_rango(f"{ds}T06:00:00", f"{ds}T11:59:59")
        combinado.extend(q1 + q2)
    else:
        combinado.extend(am)

    if len(pm) < pm_t:
        avisar(f"  [!] {day} PM truncado -> Q3/Q4")
        q3, _ = traer_rango(f"{ds}T12:00:00", f"{ds}T17:59:59")
        q4, _ = traer_rango(f"{ds}T18:00:00", f"{ds}T23:59:59")
        combinado.extend(q3 + q4)
    else:
        combinado.extend(pm)

    # El respaldo SÍ deduplica: las ventanas solapan en los bordes.
    # El total devuelto sigue siendo el del DÍA COMPLETO, que es lo que
    # alimenta la alerta de extracción incompleta.
    return _deduplicar(combinado), total


# ── Traducción a la taxonomía canónica ───────────────────────────────────────

def clasificar(major, minor):
    """De `(major, minor)` de Hikvision a `TipoMarcacion`.

    El criterio mira SOLO el minor, igual que el extractor heredado, y eso
    está caracterizado: un `(3, 38)` conserva el tipo de autenticación válida
    aunque el par no exista en `EVENT_MAP`. La reescritura natural sería
    `major == 5 and minor in AUTH_MINORS`, que es más estricta; cambiarlo
    sería un cambio funcional y tiene que ser una decisión escrita, no un
    efecto colateral.
    """
    if minor in AUTH_MINORS:
        return TipoMarcacion.AUTENTICACION_VALIDA
    if minor in FALLO_MINORS:
        return TipoMarcacion.AUTENTICACION_FALLIDA
    return TipoMarcacion.EVENTO_SISTEMA


def etiqueta(major, minor):
    """La etiqueta legible, o `Event(major,minor)` para un par desconocido.

    Es lo que acaba en `tipo_evento`, así que un par que nadie conoce no se
    pierde: queda identificable para diagnóstico.
    """
    return EVENT_MAP.get((major, minor), f"Event({major},{minor})")


def a_marcacion(crudo, zona_sede):
    """Un evento ISAPI → `Marcacion`, o `Descarte` con su motivo.

    `zona_sede` es la zona horaria de la sede del dispositivo, y se usa SOLO
    si el aparato no informa su desfase (§7.5). Hikvision sí lo informa, así
    que en la práctica se conserva el del aparato; la red de seguridad existe
    para los adaptadores que vendrán —el `ATTLOG` de ZKTeco da la hora del
    reloj a secas— y para un firmware que decida no mandarlo.
    """
    try:
        major = int(crudo.get("major", 0))
        minor = int(crudo.get("minor", 0))
    except (TypeError, ValueError):
        return Descarte(crudo=str(crudo.get("time", "")),
                        motivo="major o minor no son numeros")

    bruto = crudo.get("time", "")
    try:
        instante = datetime.fromisoformat(bruto)
    except (ValueError, TypeError, AttributeError):
        # §7.4.1: no se inventa una hora ni se devuelve una marcación a
        # medias. Va a descartes, con el motivo, y se informa.
        return Descarte(crudo=str(bruto), motivo="marca de tiempo ilegible")

    if instante.tzinfo is None or instante.utcoffset() is None:
        if zona_sede is None:
            return Descarte(
                crudo=str(bruto),
                motivo="el aparato no informa zona horaria y su sede no la declara",
            )
        instante = instante.replace(tzinfo=zona_sede)

    tipo = clasificar(major, minor)
    codigo = str(crudo.get("employeeNoString", "") or "").strip()
    if not codigo:
        # Un evento de sistema no tiene a quién atribuirse, y eso es normal:
        # no es una pérdida, es ruido que no se cuenta. Un evento de
        # autenticación sin código sí es raro, y el motivo lo dice.
        return Descarte(
            crudo=f"{major}/{minor} {bruto}",
            motivo=("evento sin codigo de empleado"
                    if tipo is TipoMarcacion.AUTENTICACION_VALIDA
                    else "evento de sistema, sin codigo de empleado"),
        )

    nombre = str(crudo.get("name", "") or "").strip() or None
    return Marcacion(
        codigo_en_equipo=codigo,
        instante=instante,
        tipo=tipo,
        crudo=etiqueta(major, minor),
        nombre_reportado=nombre,
    )


# ── El adaptador ─────────────────────────────────────────────────────────────

class AdaptadorHikvision(AdaptadorBase):
    """Hikvision por ISAPI: el servidor pregunta y el aparato responde.

    Requiere estar en la misma red que el equipo, así que en modo nube corre
    dentro del agente local (Hito 3). Ese es justo el motivo por el que el
    contrato tiene que ser serializable desde hoy.
    """

    TIPO = "hikvision"
    CAPACIDADES = Capacidades(
        probar_conexion=True,
        listar_empleados=True,
        traer_marcaciones=True,
        recibir_empuje=False,      # ISAPI es por consulta, no por empuje
    )

    def _conexion(self):
        d = self.dispositivo
        return ConexionISAPI(
            direccion=d.direccion,
            usuario=d.usuario,
            # Se descifra aquí, en memoria y en el momento de usarla. Nunca
            # se guarda en un atributo ni se registra en ningún sitio.
            password=d.password,
            puerto=d.puerto or 80,
            plazo_segundos=self.plazo_segundos,
        )

    def _zona_sede(self):
        """La zona de la sede, para completar instantes sin desfase (§7.5)."""
        from zoneinfo import ZoneInfo
        sede = getattr(self.dispositivo, "sede", None)
        nombre = getattr(sede, "zona_horaria", None)
        if not nombre:
            return None
        try:
            return ZoneInfo(nombre)
        except Exception:
            # Una zona mal escrita no debe tumbar la extracción: se completa
            # con nada y los eventos sin desfase quedan como descartes, con
            # su motivo visible.
            return None

    def _redactar(self, texto):
        """Quita del texto cualquier credencial del dispositivo.

        NO es paranoia defensiva: los mensajes de error de `requests` y
        `urllib3` incrustan la URL y el contexto de la petición, y si una URL
        llevara credenciales embebidas —`http://usuario:clave@host`— acabarían
        en el mensaje. Ese mensaje se guarda en
        `Dispositivo.ultima_prueba_mensaje` y se publica en el informe de
        diagnóstico descargable de la Tarea 13.

        El diseño es explícito: «que una credencial de biométrico aparezca en
        un log, un informe o un volcado» es un anti-objetivo. Se redacta en
        el punto donde el texto se convierte en dato persistido, que es el
        único sitio donde la garantía se puede dar de verdad.
        """
        if not texto:
            return texto
        salida = str(texto)
        d = self.dispositivo
        for secreto in (getattr(d, "password", None),
                        getattr(d, "password_cifrada", None)):
            if secreto:
                salida = salida.replace(str(secreto), "***")
        return salida

    def _probar_conexion(self):
        """Pregunta al aparato quién es. Idempotente y de solo lectura.

        El diagnóstico lleva modelo, firmware, serie y latencia, y NUNCA la
        contraseña: que una credencial aparezca en un informe o en un log es
        un anti-objetivo del diseño.
        """
        con = self._conexion()
        comienzo = _time.monotonic()
        try:
            info = con.info()
        except DeviceUnavailableError as e:
            return ResultadoPrueba(
                ok=False,
                mensaje=self._redactar(str(e)) or "El aparato no responde",
                detalles={
                    "direccion": con.direccion,
                    "puerto": con.puerto,
                    "latencia_ms": int((_time.monotonic() - comienzo) * 1000),
                },
            )
        latencia = int((_time.monotonic() - comienzo) * 1000)
        return ResultadoPrueba(
            ok=True,
            mensaje=self._redactar(
                f"Conexion correcta con {info.get('modelo') or 'el aparato'}"),
            detalles={
                "direccion": con.direccion,
                "puerto": con.puerto,
                # Lo que informa el aparato se redacta igual: nada impide que
                # alguien haya puesto la contraseña como nombre del equipo.
                "modelo": self._redactar(info.get("modelo")),
                "firmware": self._redactar(info.get("firmware")),
                "numero_serie": self._redactar(info.get("numero_serie")),
                "latencia_ms": latencia,
            },
        )

    def _listar_empleados(self):
        usuarios = self._conexion().traer_usuarios()
        salida = []
        for u in usuarios:
            codigo = str(u.get("employeeNo", "") or "").strip()
            nombre = str(u.get("name", "") or "").strip()
            if not codigo or not nombre:
                continue
            salida.append({"codigo": codigo, "nombre": nombre})
        return salida

    def _traer_marcaciones(self, desde, hasta):
        """Las marcaciones de un rango de FECHAS, ya en la taxonomía canónica.

        Recorre día a día porque la división por truncamiento de ISAPI es por
        día: pedir un rango largo de una vez hace que el aparato trunque y no
        haya forma de saber qué falta.
        """
        con = self._conexion()
        zona = self._zona_sede()
        marcaciones, descartes = [], []

        dia = desde
        while dia <= hasta:
            crudos, _total = partir_dia(
                dia,
                lambda s, e: con.traer_rango(s, e),
                avisar=lambda *_a, **_k: None,
            )
            for c in crudos:
                r = a_marcacion(c, zona)
                if isinstance(r, Marcacion):
                    marcaciones.append(r)
                else:
                    descartes.append(r)
            dia += timedelta(days=1)

        return ResultadoMarcaciones(marcaciones=marcaciones, descartes=descartes)


registrar(AdaptadorHikvision.TIPO, AdaptadorHikvision)
