"""
tests/test_caracterizacion_hikvision.py
Pruebas de caracterización del extractor Hikvision (Tarea 2 del plan
2026-11-10-plataforma-multibiometrico).

Fijan lo que `extractor_hikvision` hace HOY, no lo que debería hacer. Si el
refactor que lo mete detrás del contrato de adaptador (Tareas 10 y 11) cambia
alguno de estos comportamientos, una de estas pruebas se pone roja y el cambio
tiene que ser una decisión consciente, no un accidente.

Algunas de las conductas fijadas aquí son discutibles (están señaladas en el
docstring de cada prueba). Se fijan igual: el valor de la caracterización es
que nadie las cambie sin verlo.

SOBRE EL FIXTURE `tests/fixtures/isapi_respuesta.json`
El plan pedía grabarlo desde el biométrico real de REDIHOS. No hubo acceso al
aparato, así que es SINTÉTICO: su forma se deriva del código que lo consume
(`fetch_range` recorre `AcsEvent.InfoList` y lee `totalMatches`; `normalize`
lee `major`, `minor`, `time`, `name`, `employeeNoString`) y de las pruebas de
`tests/test_extractor.py`, escritas contra el sistema real. Nombres y
documentos son inventados. DEBE sustituirse por una captura real anonimizada
en cuanto haya acceso al aparato; estas pruebas están escritas para seguir
valiendo con esa captura si conserva los nueve casos descritos en el propio
archivo.

Tres de esos nueve casos NO pueden venir de una captura real: la hora
inválida `2026-13-45T99:00:00`, el duplicado exacto y el par desconocido
`(5,150)`. Cuando llegue la captura, lo honesto es partir el fixture en dos:
la captura real para fijar la FORMA, y los casos límite sintéticos aparte.

CHOQUES CON EL CONTRATO DE LA TAREA 10 — YA RESUELTOS, LEER ANTES DE LA FASE 2
Estas pruebas destaparon dos contradicciones entre lo que el extractor hace
hoy y el contrato de adaptador de la Tarea 10. Están resueltas en el diseño
(§7.4.1, §7.4.2 y §7.4.3) y reflejadas en el plan. Resumen:

1. HORA ILEGIBLE. `Marcacion.instante` es obligatorio y con zona, así que una
   marca con hora ilegible no puede cruzar el contrato. Hoy se guarda como
   fila con `fecha` y `hora` NULL, que no sirve para nada: no se asigna a
   ningún día, no sale en ningún informe, y ocupa un hueco en la restricción
   de unicidad. Resuelto: pasa a ser un DESCARTE INFORMADO, por el mismo
   canal que la alerta de extracción incompleta.
   → `test_save_to_db_guarda_la_marca_con_fecha_nula_si_la_hora_era_invalida`
     es una de las dos pruebas AUTORIZADAS a cambiar, y la cambia la Tarea 11.

2. EL NOMBRE. El contrato no llevaba nombre, pero hoy el nombre hace tres
   trabajos: filtrar (sin nombre no se guarda), deduplicar cuando no hay
   código, e identificar por igualdad de cadenas. Los tres pasan a otras
   manos —la taxonomía, la unicidad de la Tarea 8 y `EmpleadoCredencial`—,
   pero queda un cuarto uso que sí lo necesita: la reconciliación humana de
   §8.3, donde mostrar «el código 9999, al que el aparato llama Ana Pérez»
   es mucho mejor que mostrar solo el código. Resuelto: `Marcacion` gana
   `nombre_reportado`, OPCIONAL y con el mismo estatuto que `crudo` — el
   núcleo nunca lo mira para decidir nada, y ninguna consulta filtra, agrupa
   ni une por él.
   → Ninguna prueba de `save_to_db` cambia: `nombre_reportado` alimenta
     `nombre_empleado` igual que hoy.

3. EL DESFASE HORARIO NO CAMBIA EN LA FASE 2.
   `test_normalize_descarta_el_desfase_horario_y_guarda_la_hora_de_pared` fija
   que hoy el `-05:00` se ignora. El adaptador construirá un instante CON
   zona, pero quien lo parte en `fecha` y `hora` lo convierte antes a la zona
   de la sede; con el aparato en `-05:00` y la sede en `America/Bogota` el
   resultado es idéntico, dígito a dígito. Los criterios solo divergen cuando
   el desfase del aparato no coincide con el de su sede, que es el caso que la
   Tarea 17 viene a detectar.
   → Es la segunda prueba AUTORIZADA a cambiar, y la cambia la TAREA 17, no
     la 11.

4. El índice único emulado de
   `test_save_to_db_no_aborta_el_lote_ante_restriccion_de_unicidad` refleja la
   restricción de HOY. La Tarea 8 la cambia a
   `(dispositivo_id, empleado_id, fecha, hora)`, y esa prueba cambiará con
   ella. Es coherente con el plan, que autoriza a la Fase 1b a tocarlas.

Fuera de los puntos 1, 3 y 4, NINGUNA otra prueba de este archivo está
autorizada a cambiar en las fases 2, 3 y 4.
"""
import json
from datetime import date, time
from pathlib import Path

import pytest

from extractor_hikvision import (
    AUTH_MINORS,
    EVENT_MAP,
    normalize,
    parse_events,
    save_to_db,
)

FIXTURE = Path(__file__).parent / "fixtures" / "isapi_respuesta.json"


@pytest.fixture(scope="module")
def respuesta_isapi():
    """Respuesta completa del endpoint AcsEvent, tal como la devuelve `r.json()`."""
    with FIXTURE.open(encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def eventos_crudos(respuesta_isapi):
    """La lista `InfoList`, que es lo que `fetch_range` acumula y entrega a `parse_events`."""
    return respuesta_isapi["AcsEvent"]["InfoList"]


def _por_minor(eventos, minor):
    """Primer evento crudo con ese `minor`. Falla claro si el fixture no lo trae.

    Compara con `int()` a propósito: `normalize` tolera que el aparato mande
    `minor` como cadena, así que una captura real que lo haga no debe tumbar
    estas pruebas por el camino equivocado."""
    for e in eventos:
        crudo = e.get("minor")
        if crudo is not None and int(crudo) == minor:
            return e
    raise AssertionError(f"El fixture no contiene ningún evento con minor={minor}")


# ── Vocabulario Hikvision: EVENT_MAP y AUTH_MINORS ───────────────────────────

def test_vocabulario_hikvision_es_exactamente_el_actual():
    """El mapeo (major, minor) -> etiqueta y el conjunto de minors que cuentan
    como autenticación válida, tal cual están hoy. El adaptador de la Tarea 11
    traduce ESTE vocabulario a la taxonomía canónica; si cambia aquí sin
    cambiar allá, se cuentan marcas de más o de menos."""
    assert AUTH_MINORS == {38, 75, 104}
    assert EVENT_MAP == {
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


# ── normalize ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("minor, etiqueta, hora_esperada", [
    (38,  "Fingerprint Recognition Passed", time(7, 52, 10)),
    (75,  "Face Authentication Passed",     time(7, 58, 41)),
    (104, "Card Authentication Passed",     time(8, 3, 5)),
])
def test_normalize_conserva_mapeo_de_eventos(eventos_crudos, minor, etiqueta, hora_esperada):
    """Para cada minor de AUTH_MINORS: etiqueta del mapa, nombre y código del
    empleado tal como vienen, fecha y hora separadas, y `Raw Time` literal."""
    crudo = _por_minor(eventos_crudos, minor)
    r = normalize(crudo)
    assert r["Event Type"] == etiqueta
    assert r["Card Holder"] == crudo["name"]
    assert r["Employee ID"] == crudo["employeeNoString"]
    assert r["Event Date"] == date(2026, 10, 13)
    assert r["Event Time"] == hora_esperada
    assert r["Raw Time"] == crudo["time"]
    # Estas seis claves son interfaz: `save_to_db` las lee por nombre y el
    # adaptador de la Tarea 11 tendrá que producir el mismo contenido. Que
    # hoy no haya ninguna más es accidental —la Tarea 5 añade
    # `dispositivo_id`—, así que se exige que estén, no que estén solas.
    assert set(r) >= {"Event Type", "Card Holder", "Employee ID",
                      "Event Date", "Event Time", "Raw Time"}


def test_normalize_descarta_el_desfase_horario_y_guarda_la_hora_de_pared(eventos_crudos):
    """ISAPI entrega `time` en ISO 8601 con desfase (`-05:00`). Hoy el desfase
    se IGNORA: se guarda la hora de pared que marcó el aparato, sin convertir
    ni conservar la zona. La Tarea 17 (zona horaria) cambiará esto a propósito;
    hasta entonces, nadie debe cambiarlo por accidente."""
    crudo = _por_minor(eventos_crudos, 38)
    assert crudo["time"].endswith("-05:00"), "el fixture debe traer desfase explícito"
    r = normalize(crudo)
    assert r["Event Time"] == time(7, 52, 10)
    assert r["Event Time"].tzinfo is None
    assert r["Raw Time"] == crudo["time"]      # el desfase sobrevive solo en el crudo


def test_normalize_devuelve_none_ante_marca_de_tiempo_invalida(eventos_crudos):
    """Marca de tiempo que no es ISO 8601: fecha y hora quedan en None, sin
    excepción, y `Raw Time` conserva la basura original para diagnóstico."""
    crudo = next(e for e in eventos_crudos if e.get("time") == "2026-13-45T99:00:00")
    r = normalize(crudo)
    assert r["Event Date"] is None
    assert r["Event Time"] is None
    assert r["Raw Time"] == "2026-13-45T99:00:00"


@pytest.mark.parametrize("crudo", [
    {"major": 5, "minor": 38, "name": "Nadie", "employeeNoString": "1", "time": ""},
    {"major": 5, "minor": 38, "name": "Nadie", "employeeNoString": "1"},          # sin clave
    {"major": 5, "minor": 38, "name": "Nadie", "employeeNoString": "1", "time": None},
], ids=["vacia", "ausente", "nula"])
def test_normalize_devuelve_none_ante_marca_de_tiempo_vacia(crudo):
    r = normalize(crudo)
    assert r["Event Date"] is None
    assert r["Event Time"] is None
    # Raw Time es `e.get("time", "")` literal: "" si falta la clave, None si viene nula.
    assert r["Raw Time"] == crudo.get("time", "")


def test_normalize_evento_de_sistema_no_produce_nombre_de_empleado(eventos_crudos):
    """Un evento de sistema (Door Locked) sale con nombre y código vacíos."""
    r = normalize(_por_minor(eventos_crudos, 21))
    assert r["Event Type"] == "Door Locked"
    assert r["Card Holder"] == ""
    assert r["Employee ID"] == ""


def test_normalize_minor_fuera_de_auth_minors_borra_nombre_aunque_el_aparato_lo_envie(eventos_crudos):
    """Autenticación FALLIDA (minor 39): aunque el aparato informe `name` y
    `employeeNoString`, hoy se descartan. El criterio es el minor, no la
    presencia de los campos. Es lo que impide que un intento fallido cuente
    como marca."""
    crudo = _por_minor(eventos_crudos, 39)
    assert crudo["name"] and crudo["employeeNoString"], "el fixture debe traer nombre en el fallido"
    r = normalize(crudo)
    assert r["Event Type"] == "Fingerprint Recognition Failed"
    assert r["Card Holder"] == ""
    assert r["Employee ID"] == ""


def test_normalize_par_desconocido_recibe_etiqueta_generica(eventos_crudos):
    """Un (major, minor) que no está en EVENT_MAP no se pierde: recibe la
    etiqueta `Event(major,minor)`, que es lo que acaba en `tipo_evento`."""
    crudo = _por_minor(eventos_crudos, 150)
    assert (5, 150) not in EVENT_MAP
    assert normalize(crudo)["Event Type"] == "Event(5,150)"


def test_normalize_decide_la_autenticacion_solo_por_el_minor_no_por_el_par():
    """Conducta de hoy, y trampa directa para la Tarea 11.

    `EVENT_MAP` tiene clave por PAR `(major, minor)`, pero la decisión de si
    algo es autenticación válida mira SOLO el minor (`minor in AUTH_MINORS`).
    Un `(3, 38)` —que no existe en el mapa— conserva nombre y código y recibe
    la etiqueta genérica.

    Al traducir `EVENT_MAP`/`AUTH_MINORS` a `TipoMarcacion`, la reescritura
    natural es `major == 5 and minor in AUTH_MINORS`, que es MÁS estricta que
    el código actual. Si el adaptador quiere ese criterio, que sea una
    decisión escrita, no un efecto colateral del refactor."""
    r = normalize({"major": 3, "minor": 38, "name": "Ana Ejemplo Uno",
                   "employeeNoString": "1001", "time": "2026-10-13T08:00:00-05:00"})
    assert r["Event Type"] == "Event(3,38)"
    assert r["Card Holder"] == "Ana Ejemplo Uno"
    assert r["Employee ID"] == "1001"


def test_normalize_sin_major_ni_minor_usa_cero_por_defecto():
    """Un evento al que le falten `major` y `minor` no revienta: hoy valen 0 y
    la etiqueta queda `Event(0,0)`. Es la conducta que hace que un firmware
    con campos distintos degrade en vez de abortar el día entero."""
    r = normalize({"time": "2026-10-13T08:00:00-05:00"})
    assert r["Event Type"] == "Event(0,0)"
    assert r["Card Holder"] == ""
    assert r["Employee ID"] == ""


def test_normalize_acepta_major_y_minor_como_cadenas():
    """`normalize` hace `int()` sobre major y minor. Si el aparato (o un
    firmware distinto) los manda como texto, el mapeo sigue funcionando."""
    r = normalize({"major": "5", "minor": "75", "name": "X", "employeeNoString": "9",
                   "time": "2026-10-13T08:00:00-05:00"})
    assert r["Event Type"] == "Face Authentication Passed"
    assert r["Card Holder"] == "X"


# ── parse_events ─────────────────────────────────────────────────────────────

def test_parse_events_no_filtra_devuelve_un_normalizado_por_evento_en_orden(eventos_crudos):
    """`parse_events` NO filtra nada (el README dice que sí, pero no es ahí):
    devuelve exactamente un dict por evento crudo, en el mismo orden, y los
    eventos de sistema pasan con nombre y código vacíos. El filtrado real
    ocurre después, en `save_to_db`. El parámetro `day` se ignora por completo."""
    parseados = parse_events(eventos_crudos, date(2026, 10, 13))
    assert len(parseados) == len(eventos_crudos) == 9
    assert [p["Raw Time"] for p in parseados] == [e.get("time") for e in eventos_crudos]
    assert [p["Event Type"] for p in parseados] == [
        "Fingerprint Recognition Passed",
        "Face Authentication Passed",
        "Card Authentication Passed",
        "Fingerprint Recognition Failed",
        "Door Locked",
        "Event(5,150)",
        "Fingerprint Recognition Passed",
        "Fingerprint Recognition Passed",
        "Face Authentication Passed",
    ]
    sin_nombre = [p for p in parseados if not p["Card Holder"]]
    assert [p["Event Type"] for p in sin_nombre] == [
        "Fingerprint Recognition Failed", "Door Locked", "Event(5,150)",
    ]
    # `day` no interviene: otro día cualquiera produce lo mismo.
    assert parse_events(eventos_crudos, date(2000, 1, 1)) == parseados


# ── save_to_db ───────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _transaccion_real_en_sqlite(request, db):
    """Aísla de verdad cada prueba que escribe en la BD.

    El fixture `db` de conftest envuelve la prueba en `connection.begin()`,
    pero con pysqlite eso NO emite `BEGIN`: el driver lo difiere hasta el
    primer INSERT. Como `save_to_db` abre un SAVEPOINT antes del INSERT, ese
    SAVEPOINT resulta ser la transacción más externa y su RELEASE CONFIRMA
    las filas; el `rollback()` final del fixture ya no tiene nada que
    deshacer y las marcas se fugan a las pruebas siguientes (hoy la suite
    heredada lo sortea usando códigos distintos en cada prueba).

    Emitir un `BEGIN` explícito antes de que `save_to_db` haga nada deja al
    SAVEPOINT anidado dentro de una transacción real, y el ROLLBACK del
    fixture `db` deshace todo, incluido el DELETE inicial que limpia lo que
    otros módulos hayan fugado. Solo aplica a pruebas que piden `db`."""
    if "db" not in request.fixturenames:
        yield
        return
    from sqlalchemy import text
    db.execute(text("BEGIN"))
    db.execute(text("DELETE FROM registros_asistencia"))
    yield


def _evento(nombre="Ana Ejemplo Uno", codigo="1001", fecha=date(2026, 10, 13),
            hora=time(7, 52, 10), tipo="Fingerprint Recognition Passed",
            crudo="2026-10-13T07:52:10-05:00"):
    """Evento ya normalizado, construido a mano, para los casos que el fixture
    no debe traer (nombres con espacios, choques de restricción...)."""
    return {"Card Holder": nombre, "Employee ID": codigo, "Event Date": fecha,
            "Event Time": hora, "Event Type": tipo, "Raw Time": crudo}


def test_save_to_db_descarta_sin_nombre_salvo_include_all(db, eventos_crudos):
    """Sobre el fixture completo: sin `include_all` se guardan solo las marcas
    con nombre (las tres válidas, la de hora inválida y la que no trae código);
    el duplicado exacto no cuenta. Con `include_all=True` entran además las
    tres sin nombre (fallida, sistema y par desconocido), con nombre vacío y
    código nulo."""
    from backend.models import RegistroAsistencia
    parseados = parse_events(eventos_crudos, date(2026, 10, 13))

    assert save_to_db(db, parseados) == 5
    nombres = {r.nombre_empleado for r in db.query(RegistroAsistencia)}
    assert nombres == {"Ana Ejemplo Uno", "Bruno Ejemplo Dos", "Carla Ejemplo Tres",
                       "Elena Ejemplo Cinco", "Dora Ejemplo Cuatro"}

    assert save_to_db(db, parseados, include_all=True) == 3
    sin_nombre = db.query(RegistroAsistencia).filter(
        RegistroAsistencia.nombre_empleado == "").all()
    assert {r.tipo_evento for r in sin_nombre} == {
        "Fingerprint Recognition Failed", "Door Locked", "Event(5,150)"}
    assert all(r.empleado_id is None for r in sin_nombre)


def test_save_to_db_persiste_los_campos_tal_cual(db, eventos_crudos):
    """Correspondencia exacta entre el dict normalizado y la fila: el código
    va a `empleado_id`, la etiqueta a `tipo_evento` y el `Raw Time` literal
    (con su desfase) a `evento_raw`."""
    from backend.models import RegistroAsistencia
    save_to_db(db, parse_events(eventos_crudos, date(2026, 10, 13)))
    fila = db.query(RegistroAsistencia).filter(
        RegistroAsistencia.empleado_id == "1001").one()
    assert fila.nombre_empleado == "Ana Ejemplo Uno"
    assert fila.fecha == date(2026, 10, 13)
    assert fila.hora == time(7, 52, 10)
    assert fila.tipo_evento == "Fingerprint Recognition Passed"
    assert fila.evento_raw == "2026-10-13T07:52:10-05:00"


def test_save_to_db_deduplica_dentro_del_mismo_lote(db, eventos_crudos):
    """El fixture trae la marca de Ana dos veces, idéntica. Solo se guarda una,
    porque la comprobación de existencia ve lo ya volcado (`flush`) en el
    mismo lote."""
    from backend.models import RegistroAsistencia
    save_to_db(db, parse_events(eventos_crudos, date(2026, 10, 13)))
    filas = db.query(RegistroAsistencia).filter(
        RegistroAsistencia.empleado_id == "1001").all()
    assert len(filas) == 1
    assert filas[0].hora == time(7, 52, 10)


def test_save_to_db_deduplica_por_codigo_ignorando_el_nombre(db):
    """Con código presente, la clave de deduplicación es (código, fecha, hora):
    la misma marca con el nombre cambiado en el aparato NO se duplica."""
    assert save_to_db(db, [_evento(nombre="Ana Ejemplo Uno")]) == 1
    assert save_to_db(db, [_evento(nombre="Ana E. Uno Renombrada")]) == 0


def test_save_to_db_sin_codigo_guarda_nulo_y_deduplica_por_nombre(db, eventos_crudos):
    """Camino de respaldo por nombre: sin `employeeNoString` la fila lleva
    `empleado_id` NULL (no cadena vacía) y la segunda extracción del mismo
    día no la duplica. Es la razón de `nulls_not_distinct` en la migración
    b7c4e19a2f30."""
    from backend.models import RegistroAsistencia
    parseados = parse_events(eventos_crudos, date(2026, 10, 13))
    save_to_db(db, parseados)
    fila = db.query(RegistroAsistencia).filter(
        RegistroAsistencia.nombre_empleado == "Dora Ejemplo Cuatro").one()
    assert fila.empleado_id is None
    assert save_to_db(db, parseados) == 0


def test_save_to_db_guarda_la_marca_con_fecha_nula_si_la_hora_era_invalida(db, eventos_crudos):
    """COMPORTAMIENTO DISCUTIBLE, fijado a propósito. Una marca con nombre pero
    con `time` ilegible hoy se guarda con `fecha` y `hora` NULL (y no vuelve a
    insertarse en la siguiente pasada). El contrato de adaptador exige un
    instante válido, así que la Tarea 11 probablemente querrá descartarla o
    avisar: cuando lo haga, esta prueba debe cambiarse de forma consciente."""
    from backend.models import RegistroAsistencia
    parseados = parse_events(eventos_crudos, date(2026, 10, 13))
    save_to_db(db, parseados)
    fila = db.query(RegistroAsistencia).filter(
        RegistroAsistencia.empleado_id == "1005").one()
    assert fila.fecha is None and fila.hora is None
    assert fila.evento_raw == "2026-13-45T99:00:00"
    assert save_to_db(db, parseados) == 0


def test_save_to_db_recorta_espacios_y_trata_el_nombre_en_blanco_como_sin_nombre(db):
    from backend.models import RegistroAsistencia
    assert save_to_db(db, [_evento(nombre="   ", codigo="1009", hora=time(9, 0))]) == 0
    assert save_to_db(db, [_evento(nombre="  Ana Ejemplo Uno  ", codigo=" 1001 ")]) == 1
    fila = db.query(RegistroAsistencia).one()
    assert fila.nombre_empleado == "Ana Ejemplo Uno"
    assert fila.empleado_id == "1001"


def test_save_to_db_no_aborta_el_lote_ante_restriccion_de_unicidad(db):
    """En producción existe `uq_registro_empleado_fecha_hora` sobre
    (empleado_id, fecha, hora) con NULLS NOT DISTINCT. Dos marcas sin código,
    con nombres distintos y la misma fecha y hora, pasan la comprobación por
    nombre y la segunda choca con la restricción. Hoy: se ignora SOLO esa,
    el lote sigue, lo ya insertado se conserva y la sesión queda usable.

    SQLite (la BD de la suite) no tiene esa restricción ni NULLS NOT
    DISTINCT; se emula con un índice único sobre COALESCE(empleado_id, '').
    El índice vive dentro de la transacción del test y se deshace con ella."""
    from sqlalchemy import text
    from backend.models import RegistroAsistencia
    db.execute(text(
        "CREATE UNIQUE INDEX uq_registro_empleado_fecha_hora_emulado "
        "ON registros_asistencia (COALESCE(empleado_id, ''), fecha, hora)"
    ))
    lote = [
        _evento(nombre="Dora Ejemplo Cuatro", codigo="", hora=time(8, 11, 47)),
        _evento(nombre="Fulano Ejemplo Seis", codigo="", hora=time(8, 11, 47)),  # choca
        _evento(nombre="Ana Ejemplo Uno", codigo="1001", hora=time(7, 52, 10)),
    ]
    assert save_to_db(db, lote) == 2
    nombres = {r.nombre_empleado for r in db.query(RegistroAsistencia)}
    assert nombres == {"Dora Ejemplo Cuatro", "Ana Ejemplo Uno"}


# ═════════════════════════════════════════════════════════════════════════════
# RED Y ORQUESTACIÓN: fetch_range, fetch_day y main
#
# Esta mitad del módulo es la que la Tarea 11 mueve detrás del contrato de
# adaptador, y hasta aquí no tenía ninguna caracterización: una revisión por
# mutación de la Tarea 2 encontró 17 cambios de comportamiento en estas tres
# funciones que la suite dejaba pasar en verde. Lo que se fija abajo es
# exactamente eso.
#
# No tocan la red: `requests.post` y `socket.create_connection` se sustituyen
# por dobles. El contrato que se fija es el que ve el aparato (el payload) y
# el que ve el núcleo (lo devuelto, lo persistido y las excepciones).
# ═════════════════════════════════════════════════════════════════════════════

import requests as _requests_mod

import extractor_hikvision as ext
from backend.models import RegistroAsistencia as _RegistroAsistencia


def _respuesta(eventos, total, status=200, json_invalido=False):
    """Doble de `requests.Response` con lo justo que `fetch_range` le pide:
    `raise_for_status()` y `json()`."""

    class _R:
        status_code = status

        def raise_for_status(self):
            if status >= 400:
                err = _requests_mod.exceptions.HTTPError("HTTP %s" % status)
                err.response = self
                raise err

        def json(self):
            if json_invalido:
                # `requests` envuelve el fallo de parseo en su propia
                # excepción, que hereda de RequestException.
                raise _requests_mod.exceptions.JSONDecodeError("sin JSON", "", 0)
            return {"AcsEvent": {"InfoList": list(eventos), "totalMatches": total}}

    return _R()


class _PostEspia:
    """Sustituto de `requests.post` que guarda los payloads y va devolviendo
    las respuestas programadas, una por llamada."""

    def __init__(self, respuestas):
        self._respuestas = list(respuestas)
        self.condiciones = []
        self.timeout = None

    def __call__(self, url, json=None, auth=None, timeout=None):
        self.condiciones.append(json["AcsEventCond"])
        self.url, self.timeout = url, timeout
        if not self._respuestas:
            raise AssertionError("fetch_range pidió más páginas de las programadas")
        return self._respuestas.pop(0)


def _evt(minor=38, hora="08:00:00", codigo="1001"):
    """Evento crudo mínimo, de los que `fetch_range` acumula sin mirar."""
    return {"major": 5, "minor": minor, "time": "2026-10-13T" + hora + "-05:00",
            "name": "Ana Ejemplo Uno", "employeeNoString": codigo}


# ── fetch_range: paginación ──────────────────────────────────────────────────

def test_fetch_range_pagina_hasta_completar_el_total_reportado(monkeypatch):
    """Tres páginas de 2, 2 y 1 para un total de 5. Hoy: `position` avanza
    `len(batch)` por página, se piden todas, y se devuelven los 5 eventos en
    orden de llegada junto al total.

    Si el avance de `position` cambia, el aparato repite o se salta eventos."""
    espia = _PostEspia([
        _respuesta([_evt(hora="08:00:00"), _evt(hora="08:01:00")], 5),
        _respuesta([_evt(hora="08:02:00"), _evt(hora="08:03:00")], 5),
        _respuesta([_evt(hora="08:04:00")], 5),
    ])
    monkeypatch.setattr(ext.requests, "post", espia)

    eventos, total = ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")

    assert total == 5
    assert [e["time"][11:19] for e in eventos] == [
        "08:00:00", "08:01:00", "08:02:00", "08:03:00", "08:04:00"]
    assert [c["searchResultPosition"] for c in espia.condiciones] == [0, 2, 4]


def test_fetch_range_reutiliza_el_searchID_entre_paginas_y_lo_cambia_entre_llamadas(monkeypatch):
    """El `searchID` es el MISMO en todas las páginas de una llamada y
    DISTINTO entre llamadas. El comentario del código dice que reutilizarlo
    entre llamadas hace que el aparato pise resultados y se pierdan eventos:
    es una regresión que ya ocurrió, así que se fija."""
    espia = _PostEspia([
        _respuesta([_evt(), _evt(hora="08:01:00")], 3),
        _respuesta([_evt(hora="08:02:00")], 3),
    ])
    monkeypatch.setattr(ext.requests, "post", espia)
    ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")
    ids_primera = {c["searchID"] for c in espia.condiciones}
    assert len(ids_primera) == 1, "una sola búsqueda comparte searchID entre páginas"

    espia2 = _PostEspia([_respuesta([_evt()], 1)])
    monkeypatch.setattr(ext.requests, "post", espia2)
    ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")
    assert espia2.condiciones[0]["searchID"] not in ids_primera


def test_fetch_range_envia_el_payload_que_el_aparato_espera(monkeypatch):
    """El filtro `major=5, minor=0` (todos los eventos de acceso), el tamaño
    de lote y las horas tal cual se las pasaron. El adaptador de la Tarea 11
    tiene que seguir pidiendo esto mismo o cambia lo que entra."""
    espia = _PostEspia([_respuesta([_evt()], 1)])
    monkeypatch.setattr(ext.requests, "post", espia)

    ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T11:59:59")

    cond = espia.condiciones[0]
    assert cond["major"] == 5
    assert cond["minor"] == 0
    assert cond["maxResults"] == ext.BATCH_SIZE == 50
    assert cond["startTime"] == "2026-10-13T00:00:00"
    assert cond["endTime"] == "2026-10-13T11:59:59"
    assert espia.timeout == 15


def test_fetch_range_corta_ante_lote_vacio_aunque_el_total_prometa_mas(monkeypatch):
    """El aparato promete 10 y a la segunda página devuelve lista vacía. Hoy:
    se corta y se devuelve lo obtenido, con el total reportado INTACTO. Esa
    discrepancia es justo lo que `main` convierte en alerta."""
    espia = _PostEspia([_respuesta([_evt(), _evt(hora="08:01:00")], 10),
                        _respuesta([], 10)])
    monkeypatch.setattr(ext.requests, "post", espia)

    eventos, total = ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")

    assert len(eventos) == 2
    assert total == 10


def test_fetch_range_devuelve_el_total_de_la_primera_pagina_pero_corta_con_el_de_la_actual(monkeypatch):
    """Dos usos distintos de `totalMatches`, y conviene no confundirlos.

    - El total DEVUELTO es el de la primera página (`total_reported`), y es el
      que alimenta la alerta de `main`.
    - El corte del bucle (`len(events) >= total`) compara contra el total de la
      página EN CURSO, no contra aquél.

    Consecuencia real: si una página posterior reporta un total mayor, el
    bucle NO se detiene ahí; sigue hasta que llegue un lote vacío. Aquí la
    primera dice 4, la segunda dice 99, y hace falta una tercera vacía para
    salir. Se devuelven 3 eventos y total 4.

    No se afirma que esto sea lo deseable —mezclar ambos totales es frágil—,
    solo que es lo que hace hoy. El adaptador de la Tarea 11 que lo cambie
    debe hacerlo a sabiendas."""
    espia = _PostEspia([_respuesta([_evt(), _evt(hora="08:01:00")], 4),
                        _respuesta([_evt(hora="08:02:00")], 99),
                        _respuesta([], 99)])
    monkeypatch.setattr(ext.requests, "post", espia)

    eventos, total = ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")

    assert len(eventos) == 3
    assert total == 4
    assert [c["searchResultPosition"] for c in espia.condiciones] == [0, 2, 3]


def test_fetch_range_tolera_una_respuesta_sin_AcsEvent(monkeypatch):
    """Una respuesta bien formada pero sin el bloque `AcsEvent` no es un error
    de red: se devuelve vacío con total 0. Un domingo sin marcaciones no debe
    parecerse a un aparato caído."""

    class _Vacia:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {}

    monkeypatch.setattr(ext.requests, "post", _PostEspia([_Vacia()]))

    assert ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59") == ([], 0)


# ── fetch_range: errores de red ──────────────────────────────────────────────

@pytest.mark.parametrize("excepcion", [
    _requests_mod.exceptions.ConnectionError("sin ruta"),
    _requests_mod.exceptions.Timeout("tarde"),
    _requests_mod.exceptions.RequestException("otra cosa"),
])
def test_fetch_range_traduce_fallos_de_red_a_DeviceUnavailableError(monkeypatch, excepcion):
    """Toda la familia de `requests` acaba como `DeviceUnavailableError`, que
    es el único tipo que `main` sabe interpretar para detener el rango sin
    perder los días ya guardados."""

    def _revienta(*a, **k):
        raise excepcion

    monkeypatch.setattr(ext.requests, "post", _revienta)

    with pytest.raises(ext.DeviceUnavailableError):
        ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")


@pytest.mark.parametrize("status", [401, 500])
def test_fetch_range_traduce_errores_HTTP_a_DeviceUnavailableError(monkeypatch, status):
    """Un 401 por contraseña errónea y un 500 del aparato también son
    `DeviceUnavailableError`, con el código en el mensaje. Si se cayera
    `raise_for_status`, un 401 pasaría por respuesta vacía legítima y el día
    se daría por bueno con cero marcas."""
    monkeypatch.setattr(ext.requests, "post",
                        _PostEspia([_respuesta([], 0, status=status)]))

    with pytest.raises(ext.DeviceUnavailableError) as exc:
        ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")
    assert str(status) in str(exc.value)


def test_fetch_range_traduce_un_JSON_invalido_a_DeviceUnavailableError(monkeypatch):
    """Una respuesta 200 cuyo cuerpo no es JSON. Hoy acaba en
    `DeviceUnavailableError` porque `JSONDecodeError` de requests hereda de
    `RequestException`; es una conducta que depende de la jerarquía de la
    librería, y por eso conviene tenerla fijada."""
    monkeypatch.setattr(ext.requests, "post",
                        _PostEspia([_respuesta([], 0, json_invalido=True)]))

    with pytest.raises(ext.DeviceUnavailableError):
        ext.fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")


# ── fetch_day: división del día y deduplicación ──────────────────────────────

class _RangoEspia:
    """Sustituto de `fetch_range` programado por ventana horaria. Registra en
    qué orden se le pidieron las ventanas."""

    def __init__(self, por_ventana):
        self._por_ventana = por_ventana
        self.ventanas = []

    def __call__(self, start_iso, end_iso, **k):
        ventana = (start_iso[11:], end_iso[11:])
        self.ventanas.append(ventana)
        if ventana not in self._por_ventana:
            raise AssertionError(
                "fetch_day pidió una ventana no programada: %s" % (ventana,))
        return self._por_ventana[ventana]


def test_fetch_day_pide_el_dia_completo_de_una_sola_vez_cuando_no_hay_truncamiento(monkeypatch):
    """Camino normal: el día entero cabe, se pide UNA ventana y los eventos se
    devuelven SIN deduplicar. El dedup solo existe en el camino de respaldo,
    y meterlo aquí borraría marcas legítimas repetidas por el aparato."""
    repetido = _evt(hora="08:00:00")
    espia = _RangoEspia({("00:00:00", "23:59:59"): ([repetido, dict(repetido)], 2)})
    monkeypatch.setattr(ext, "fetch_range", espia)

    eventos, total = ext.fetch_day(date(2026, 10, 13))

    assert espia.ventanas == [("00:00:00", "23:59:59")]
    assert len(eventos) == 2, "el camino normal no deduplica"
    assert total == 2


def test_fetch_day_divide_en_AM_y_PM_cuando_el_dia_viene_truncado(monkeypatch):
    """El aparato promete 4 y entrega 1: se reintenta partiendo el día en dos
    mitades con los límites exactos 11:59:59 / 12:00:00. El total devuelto
    sigue siendo el del DÍA COMPLETO, que es lo que alimenta la alerta."""
    espia = _RangoEspia({
        ("00:00:00", "23:59:59"): ([_evt(hora="08:00:00")], 4),
        ("00:00:00", "11:59:59"): ([_evt(hora="08:00:00"), _evt(hora="09:00:00")], 2),
        ("12:00:00", "23:59:59"): ([_evt(hora="17:00:00"), _evt(hora="18:00:00")], 2),
    })
    monkeypatch.setattr(ext, "fetch_range", espia)

    eventos, total = ext.fetch_day(date(2026, 10, 13))

    assert espia.ventanas == [("00:00:00", "23:59:59"),
                              ("00:00:00", "11:59:59"),
                              ("12:00:00", "23:59:59")]
    assert [e["time"][11:19] for e in eventos] == [
        "08:00:00", "09:00:00", "17:00:00", "18:00:00"]
    assert total == 4


def test_fetch_day_parte_la_manana_en_Q1_y_Q2_si_la_manana_sigue_truncada(monkeypatch):
    """Segundo nivel de división, solo en la mitad que lo necesita: la mañana
    se parte en 00:00-05:59 y 06:00-11:59, y la tarde se deja como está.
    Fijar los límites importa: moverlos deja un hueco por el que se pierden
    marcas sin que nada falle."""
    espia = _RangoEspia({
        ("00:00:00", "23:59:59"): ([_evt(hora="08:00:00")], 4),
        ("00:00:00", "11:59:59"): ([_evt(hora="08:00:00")], 3),
        ("12:00:00", "23:59:59"): ([_evt(hora="17:00:00")], 1),
        ("00:00:00", "05:59:59"): ([_evt(hora="05:00:00")], 1),
        ("06:00:00", "11:59:59"): ([_evt(hora="08:00:00"), _evt(hora="09:00:00")], 2),
    })
    monkeypatch.setattr(ext, "fetch_range", espia)

    eventos, _ = ext.fetch_day(date(2026, 10, 13))

    assert ("00:00:00", "05:59:59") in espia.ventanas
    assert ("06:00:00", "11:59:59") in espia.ventanas
    assert ("12:00:00", "17:59:59") not in espia.ventanas, "la tarde no se partió"
    assert [e["time"][11:19] for e in eventos] == [
        "05:00:00", "08:00:00", "09:00:00", "17:00:00"]


def test_fetch_day_parte_la_tarde_en_Q3_y_Q4_si_la_tarde_sigue_truncada(monkeypatch):
    """El simétrico: 12:00-17:59 y 18:00-23:59, con la mañana intacta."""
    espia = _RangoEspia({
        ("00:00:00", "23:59:59"): ([_evt(hora="08:00:00")], 4),
        ("00:00:00", "11:59:59"): ([_evt(hora="08:00:00")], 1),
        ("12:00:00", "23:59:59"): ([_evt(hora="17:00:00")], 3),
        ("12:00:00", "17:59:59"): ([_evt(hora="17:00:00")], 1),
        ("18:00:00", "23:59:59"): ([_evt(hora="19:00:00"), _evt(hora="20:00:00")], 2),
    })
    monkeypatch.setattr(ext, "fetch_range", espia)

    eventos, _ = ext.fetch_day(date(2026, 10, 13))

    assert ("12:00:00", "17:59:59") in espia.ventanas
    assert ("18:00:00", "23:59:59") in espia.ventanas
    assert ("00:00:00", "05:59:59") not in espia.ventanas, "la mañana no se partió"
    assert [e["time"][11:19] for e in eventos] == [
        "08:00:00", "17:00:00", "19:00:00", "20:00:00"]


def test_fetch_day_deduplica_el_camino_de_respaldo_por_major_minor_hora_y_codigo(monkeypatch):
    """Las ventanas solapan en los bordes, así que el respaldo SÍ deduplica, y
    la clave es exactamente `(major, minor, time, employeeNoString)`. Dos
    personas distintas en el mismo instante NO son duplicado: el nombre no
    entra en la clave, pero el código sí."""
    duplicado = _evt(hora="08:00:00", codigo="1001")
    mismo_instante_otra_persona = _evt(hora="08:00:00", codigo="1002")
    otro_minor = _evt(minor=75, hora="08:00:00", codigo="1001")
    espia = _RangoEspia({
        ("00:00:00", "23:59:59"): ([duplicado], 9),
        ("00:00:00", "11:59:59"): ([duplicado, dict(duplicado),
                                    mismo_instante_otra_persona, otro_minor], 4),
        ("12:00:00", "23:59:59"): ([duplicado], 1),
    })
    monkeypatch.setattr(ext, "fetch_range", espia)

    eventos, total = ext.fetch_day(date(2026, 10, 13))

    claves = [(e["minor"], e["time"], e["employeeNoString"]) for e in eventos]
    assert len(claves) == len(set(claves)) == 3
    assert total == 9


# ── main: orquestación del rango ─────────────────────────────────────────────

class _ContextoNulo:
    """Lo que devuelve un `socket.create_connection` que sí conectó."""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def main_aislado(monkeypatch, db):
    """`main` contra la base de pruebas, sin red.

    Sustituye el check de socket (que abriría una conexión de verdad) y
    `SessionLocal` por la sesión del test. `main` cierra la sesión en su
    `finally`, pero el fixture `db` la necesita viva después para comprobar lo
    guardado, así que `close` se neutraliza."""
    monkeypatch.setattr(ext.socket, "create_connection",
                        lambda *a, **k: _ContextoNulo())
    monkeypatch.setattr(ext, "SessionLocal", lambda: db)
    monkeypatch.setattr(db, "close", lambda: None)
    return monkeypatch


def test_main_recorre_el_rango_con_el_ultimo_dia_incluido(main_aislado, db):
    """El rango es INCLUSIVO en los dos extremos: del 13 al 15 son tres días.
    Un `<` en lugar de `<=` perdería el último día de cada extracción, que es
    casi siempre el día en curso."""
    pedidos = []

    def _dia(day, **k):
        pedidos.append(day)
        return [], 0

    main_aislado.setattr(ext, "fetch_day", _dia)

    ext.main("2026-10-13", "2026-10-15")

    assert pedidos == [date(2026, 10, 13), date(2026, 10, 14), date(2026, 10, 15)]


def test_main_guarda_solo_las_marcas_con_nombre(main_aislado, db):
    """Sin `--all`, `main` llama a `save_to_db` con `include_all=False`: los
    eventos de sistema NO entran en la base. Forzarlo a `True` metería todo el
    ruido del aparato en los informes de asistencia."""
    crudos = [_evt(hora="08:00:00"),
              {"major": 5, "minor": 21, "time": "2026-10-13T09:00:00-05:00"}]
    main_aislado.setattr(ext, "fetch_day", lambda day, **k: (crudos, 2))

    ext.main("2026-10-13", "2026-10-13")

    filas = db.query(_RegistroAsistencia).all()
    assert len(filas) == 1
    assert filas[0].nombre_empleado == "Ana Ejemplo Uno"


def test_main_registra_alerta_cuando_el_aparato_reporto_mas_de_lo_descargado(main_aislado, db):
    """`len(raw) < total_esperado` persiste una alerta de extracción. Es la
    única señal de que el aparato tenía marcas que no se pudieron bajar: si se
    cae, la pérdida es silenciosa."""
    llamadas = []
    main_aislado.setattr(
        ext.config_service, "add_alerta_extraccion",
        lambda db_, dia, esperado, obtenido: llamadas.append((dia, esperado, obtenido)))
    main_aislado.setattr(
        ext.config_service, "clear_alerta_extraccion",
        lambda db_, dia: llamadas.append(("limpiada", dia)))
    main_aislado.setattr(ext, "fetch_day", lambda day, **k: ([_evt()], 7))

    ext.main("2026-10-13", "2026-10-13")

    assert llamadas == [(date(2026, 10, 13), 7, 1)]


def test_main_limpia_la_alerta_cuando_el_dia_se_completa(main_aislado, db):
    """El caso contrario: descargado == reportado limpia cualquier alerta
    previa de ese día. Sin esto, una alerta de un día ya resuelto se queda
    para siempre en el panel."""
    llamadas = []
    main_aislado.setattr(
        ext.config_service, "add_alerta_extraccion",
        lambda db_, dia, esperado, obtenido: llamadas.append(("añadida", dia)))
    main_aislado.setattr(
        ext.config_service, "clear_alerta_extraccion",
        lambda db_, dia: llamadas.append(("limpiada", dia)))
    main_aislado.setattr(ext, "fetch_day", lambda day, **k: ([_evt()], 1))

    ext.main("2026-10-13", "2026-10-13")

    assert llamadas == [("limpiada", date(2026, 10, 13))]


def test_main_conserva_los_dias_anteriores_cuando_el_aparato_cae_a_mitad_del_rango(main_aislado, db):
    """La conducta de la que dependen `backend/main.py:128` y `:242`.

    El día 13 se descarga y se commitea; el 14 falla con
    `DeviceUnavailableError`. Hoy: la excepción se PROPAGA (el llamador no
    debe avanzar `ultima_extraccion`) y lo del día 13 SOBREVIVE, porque el
    commit es por día. Un commit único al final perdería el día bueno."""

    def _dia(day, **k):
        if day == date(2026, 10, 13):
            return [_evt(hora="08:00:00")], 1
        raise ext.DeviceUnavailableError("el aparato dejó de responder")

    main_aislado.setattr(ext, "fetch_day", _dia)

    with pytest.raises(ext.DeviceUnavailableError):
        ext.main("2026-10-13", "2026-10-15")

    filas = db.query(_RegistroAsistencia).all()
    assert len(filas) == 1, "el día ya commiteado no se pierde"
    assert filas[0].fecha == date(2026, 10, 13)


def test_main_aborta_sin_consultar_si_el_check_de_socket_falla(monkeypatch, db):
    """Antes de gastar timeouts de 15 s por sub-consulta, `main` hace un
    connect TCP al puerto 80. Si falla, es `DeviceUnavailableError` y
    `fetch_day` no se llama NI UNA vez."""

    def _no_conecta(*a, **k):
        raise OSError("red inalcanzable")

    monkeypatch.setattr(ext.socket, "create_connection", _no_conecta)
    monkeypatch.setattr(ext, "SessionLocal", lambda: db)
    monkeypatch.setattr(ext, "fetch_day",
                        lambda *a, **k: pytest.fail("no debió consultarse el aparato"))

    with pytest.raises(ext.DeviceUnavailableError):
        ext.main("2026-10-13", "2026-10-13")
