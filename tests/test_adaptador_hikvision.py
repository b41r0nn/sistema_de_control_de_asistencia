"""
tests/test_adaptador_hikvision.py
El adaptador Hikvision. Tarea 11 del plan
2026-11-10-plataforma-multibiometrico.

QUÉ SE PRUEBA AQUÍ Y QUÉ NO
La traducción del vocabulario Hikvision a la taxonomía canónica, la
construcción del instante con zona, los descartes, y que la configuración
salga del dispositivo y no de ninguna constante.

El TRANSPORTE —paginación, división del día, traducción de errores de red—
ya está cubierto por `tests/test_caracterizacion_hikvision.py`, que lo
ejercita a través de la fachada `extractor_hikvision`. No se duplica aquí:
son el mismo código, y la caracterización es la que garantiza que el refactor
no lo cambió.
"""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.adaptadores import Descarte, Marcacion, ResultadoMarcaciones, TipoMarcacion, crear
from backend.adaptadores.hikvision import (
    AUTH_MINORS,
    EVENT_MAP,
    AdaptadorHikvision,
    DeviceUnavailableError,
    a_marcacion,
    clasificar,
    etiqueta,
)
from backend.models import Dispositivo, Sede

RAIZ = Path(__file__).resolve().parent.parent
BOGOTA = timezone(timedelta(hours=-5))


@pytest.fixture
def dispositivo(db):
    sede = Sede(nombre="Principal", zona_horaria="America/Bogota")
    db.add(sede)
    db.commit()
    d = Dispositivo(sede_id=sede.id, tipo="hikvision", direccion="10.0.0.1",
                    puerto=80, usuario="admin", numero_serie="SN-HIK")
    d.password = "secreta123"
    db.add(d)
    db.commit()
    return d


def _crudo(minor=38, major=5, hora="2026-10-13T07:52:10-05:00",
           codigo="1001", nombre="Pérez, Ana"):
    e = {"major": major, "minor": minor, "time": hora}
    if codigo is not None:
        e["employeeNoString"] = codigo
    if nombre is not None:
        e["name"] = nombre
    return e


# ── La traducción del vocabulario ────────────────────────────────────────────

def test_adaptador_hikvision_traduce_minor_38_a_autenticacion_valida():
    """La prueba que el plan pide por nombre. El núcleo decide con `tipo`, y
    de esta traducción depende qué se cuenta como asistencia."""
    m = a_marcacion(_crudo(minor=38), None)

    assert isinstance(m, Marcacion)
    assert m.tipo is TipoMarcacion.AUTENTICACION_VALIDA
    assert m.cuenta_para_asistencia


@pytest.mark.parametrize("minor", sorted(AUTH_MINORS))
def test_los_tres_minors_de_autenticacion_cuentan_como_validos(minor):
    """Huella (38), rostro (75) y tarjeta (104). Los tres son asistencia."""
    assert clasificar(5, minor) is TipoMarcacion.AUTENTICACION_VALIDA


@pytest.mark.parametrize("minor", [39, 76])
def test_un_intento_fallido_se_traduce_a_fallido_y_no_cuenta(minor):
    """Un intento fallido no es asistencia, pero tampoco ruido: se guarda
    para diagnóstico. Contarlo como válido dejaría entrar a gente que no
    consiguió autenticarse."""
    assert clasificar(5, minor) is TipoMarcacion.AUTENTICACION_FALLIDA
    assert not a_marcacion(_crudo(minor=minor), None).cuenta_para_asistencia


@pytest.mark.parametrize("major, minor", [(5, 21), (5, 22), (3, 112), (3, 1029)])
def test_las_puertas_y_los_eventos_remotos_son_eventos_de_sistema(major, minor):
    assert clasificar(major, minor) is TipoMarcacion.EVENTO_SISTEMA


def test_la_autenticacion_se_decide_solo_por_el_minor():
    """Conducta heredada y caracterizada: el criterio mira SOLO el minor, no
    el par. Un `(3, 38)` cuenta como autenticación válida aunque el par no
    exista en `EVENT_MAP`.

    La reescritura natural al traducir habría sido
    `major == 5 and minor in AUTH_MINORS`, que es MÁS estricta. Cambiarlo
    sería un cambio funcional encubierto en un refactor que se declaró sin
    cambio funcional."""
    assert clasificar(3, 38) is TipoMarcacion.AUTENTICACION_VALIDA

    m = a_marcacion(_crudo(major=3, minor=38), None)
    assert m.tipo is TipoMarcacion.AUTENTICACION_VALIDA
    # Y la etiqueta delata que el par es desconocido, para quien depure.
    assert m.crudo == "Event(3,38)"


def test_un_par_desconocido_conserva_una_etiqueta_identificable():
    """Un `(major, minor)` que nadie conoce no se pierde: queda con su
    etiqueta genérica, que es lo que acaba en `tipo_evento`."""
    assert (5, 150) not in EVENT_MAP
    assert etiqueta(5, 150) == "Event(5,150)"
    assert a_marcacion(_crudo(minor=150), None).crudo == "Event(5,150)"


def test_el_crudo_lleva_la_etiqueta_del_fabricante_no_el_tipo_canonico():
    """`crudo` conserva el vocabulario de la marca, al lado de la taxonomía
    (§7.4). El núcleo nunca lo mira para decidir, pero sin él un diagnóstico
    no puede reconstruir qué informó el aparato."""
    m = a_marcacion(_crudo(minor=104), None)
    assert m.crudo == "Card Authentication Passed"
    assert m.tipo is TipoMarcacion.AUTENTICACION_VALIDA


# ── El instante y su zona ────────────────────────────────────────────────────

def test_el_instante_conserva_el_desfase_que_informa_el_aparato():
    """Hikvision informa el desfase. El adaptador lo conserva en vez de
    descartarlo, que es lo que hacía el extractor heredado."""
    m = a_marcacion(_crudo(hora="2026-10-13T07:52:10-05:00"), None)

    assert m.instante.utcoffset() == timedelta(hours=-5)
    assert m.instante.hour == 7 and m.instante.minute == 52


def test_un_aparato_sin_desfase_hereda_la_zona_de_su_sede():
    """§7.5. Es la red de seguridad para los adaptadores que vendrán —el
    `ATTLOG` de ZKTeco da la hora del reloj a secas— y para un firmware
    Hikvision que decida no mandar el desfase."""
    from zoneinfo import ZoneInfo

    m = a_marcacion(_crudo(hora="2026-10-13T07:52:10"), ZoneInfo("America/Bogota"))

    assert isinstance(m, Marcacion)
    assert m.instante.utcoffset() == timedelta(hours=-5)


def test_sin_desfase_y_sin_zona_de_sede_es_un_descarte_con_motivo():
    """No se inventa una zona. Suponer UTC metería las marcas cinco horas
    más tarde, en el día equivocado, sin que nada fallara."""
    d = a_marcacion(_crudo(hora="2026-10-13T07:52:10"), None)

    assert isinstance(d, Descarte)
    assert "zona horaria" in d.motivo


# ── Descartes ────────────────────────────────────────────────────────────────

def test_una_hora_ilegible_produce_descarte_no_marcacion():
    """§7.4.1, el primer choque resuelto. `instante` es obligatorio, así que
    no se inventa una hora ni se devuelve una marcación a medias."""
    d = a_marcacion(_crudo(hora="2026-13-45T99:00:00"), None)

    assert isinstance(d, Descarte)
    assert d.motivo == "marca de tiempo ilegible"
    assert "2026-13-45" in d.crudo


@pytest.mark.parametrize("hora", ["", None])
def test_una_hora_vacia_o_nula_tambien_descarta(hora):
    assert isinstance(a_marcacion(_crudo(hora=hora), None), Descarte)


def test_una_autenticacion_sin_codigo_descarta_diciendo_que_es_raro():
    """Pasa de verdad: hay autenticaciones que no reportan
    `employeeNoString`. Sin código no hay a quién atribuir la marca, pero el
    motivo distingue este caso del ruido normal, porque este SÍ es una marca
    real que se está perdiendo."""
    d = a_marcacion(_crudo(minor=38, codigo=None), None)

    assert isinstance(d, Descarte)
    assert d.motivo == "evento sin codigo de empleado"


def test_un_evento_de_sistema_sin_codigo_descarta_como_ruido():
    """Una puerta que se cierra no tiene dueño, y eso es normal: no es una
    pérdida. El motivo lo dice, para que nadie persiga un fantasma."""
    d = a_marcacion(_crudo(minor=21, codigo=None, nombre=None), None)

    assert isinstance(d, Descarte)
    assert "evento de sistema" in d.motivo


def test_major_o_minor_no_numericos_descartan_en_vez_de_reventar():
    """Un firmware que mande basura en esos campos no debe tumbar la
    extracción del día entero."""
    d = a_marcacion({"major": "cinco", "minor": 38,
                     "time": "2026-10-13T07:52:10-05:00"}, None)
    assert isinstance(d, Descarte)


# ── El nombre reportado ──────────────────────────────────────────────────────

def test_el_nombre_del_aparato_viaja_para_la_reconciliacion():
    """§7.4.2: existe para que «el código 9999, al que el aparato llama Ana
    Pérez» sea reconciliable. El núcleo nunca lo mira para decidir."""
    m = a_marcacion(_crudo(nombre="  Pérez, Ana  "), None)
    assert m.nombre_reportado == "Pérez, Ana"


def test_sin_nombre_el_campo_queda_en_nulo_y_no_en_cadena_vacia():
    """Nulo significa «el aparato no lo informa». Una cadena vacía se
    mostraría como un nombre en blanco en la pantalla de reconciliación."""
    m = a_marcacion(_crudo(nombre=""), None)
    assert m.nombre_reportado is None


def test_el_nombre_se_conserva_aunque_el_evento_no_sea_autenticacion():
    """Diferencia deliberada con `normalize`, que BORRA el nombre en los
    eventos no-auth porque allí el nombre decidía qué se guardaba. En el
    contrato el filtro lo hace `tipo`, así que el nombre puede conservarse
    para diagnóstico sin que afecte al cálculo."""
    m = a_marcacion(_crudo(minor=39, nombre="Pérez, Ana"), None)
    assert m.tipo is TipoMarcacion.AUTENTICACION_FALLIDA
    assert m.nombre_reportado == "Pérez, Ana"
    assert not m.cuenta_para_asistencia


# ── El adaptador completo, contra un aparato simulado ────────────────────────

class _RespuestaFalsa:
    def __init__(self, datos, status=200):
        self._datos = datos
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests as req
            err = req.exceptions.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err

    def json(self):
        return self._datos


def test_el_adaptador_se_obtiene_del_registro_por_el_tipo_del_dispositivo(dispositivo):
    """El punto por el que entra la orquestación de la Tarea 15: recibe una
    fila y devuelve algo que cumple el contrato, sin saber de qué marca es."""
    a = crear(dispositivo)
    assert isinstance(a, AdaptadorHikvision)
    assert a.capacidades().traer_marcaciones is True
    assert a.capacidades().recibir_empuje is False


def test_el_adaptador_lee_la_configuracion_del_dispositivo(dispositivo, monkeypatch):
    """Lo que esta tarea existe para conseguir: la dirección, el puerto y las
    credenciales salen de la FILA, en tiempo de ejecución. Antes venían de
    constantes de módulo leídas del entorno al importar."""
    import requests

    capturado = {}

    def _post(url, json=None, auth=None, timeout=None):
        capturado["url"] = url
        capturado["usuario"] = auth.username
        capturado["password"] = auth.password
        return _RespuestaFalsa({"AcsEvent": {"InfoList": [], "totalMatches": 0}})

    monkeypatch.setattr(requests, "post", _post)

    crear(dispositivo).traer_marcaciones(date(2026, 10, 13), date(2026, 10, 13))

    assert capturado["url"].startswith("http://10.0.0.1:80/ISAPI/")
    assert capturado["usuario"] == "admin"
    # La contraseña se descifra en memoria, en el momento de usarla.
    assert capturado["password"] == "secreta123"


def test_traer_marcaciones_separa_lo_valido_de_los_descartes(dispositivo, monkeypatch):
    """El resultado lleva las dos cosas juntas, para que la pérdida no sea
    invisible."""
    import requests

    eventos = [
        _crudo(minor=38, codigo="1001", hora="2026-10-13T07:52:10-05:00"),
        _crudo(minor=21, codigo=None, nombre=None, hora="2026-10-13T09:00:00-05:00"),
        _crudo(minor=38, codigo="1002", hora="2026-13-45T99:00:00"),
    ]
    monkeypatch.setattr(requests, "post", lambda *a, **k: _RespuestaFalsa(
        {"AcsEvent": {"InfoList": eventos, "totalMatches": len(eventos)}}))

    r = crear(dispositivo).traer_marcaciones(date(2026, 10, 13), date(2026, 10, 13))

    assert isinstance(r, ResultadoMarcaciones)
    assert [m.codigo_en_equipo for m in r.marcaciones] == ["1001"]
    motivos = sorted(d.motivo for d in r.descartes)
    assert motivos == ["evento de sistema, sin codigo de empleado",
                       "marca de tiempo ilegible"]


def test_lo_que_devuelve_el_adaptador_cruza_la_red_sin_perdida(dispositivo, monkeypatch):
    """La prueba que protege el Hito 3 con un adaptador REAL, no con uno de
    juguete: si esto fallara en la Fase 7 habría que rehacer las fases 2, 3,
    4, 6 y 8."""
    import json

    import requests

    eventos = [_crudo(minor=75, codigo="1002", nombre="Gómez, Luis")]
    monkeypatch.setattr(requests, "post", lambda *a, **k: _RespuestaFalsa(
        {"AcsEvent": {"InfoList": eventos, "totalMatches": 1}}))

    r = crear(dispositivo).traer_marcaciones(date(2026, 10, 13), date(2026, 10, 13))

    assert ResultadoMarcaciones.desde_dict(json.loads(json.dumps(r.a_dict()))) == r


def test_traer_marcaciones_recorre_dia_a_dia(dispositivo, monkeypatch):
    """La división por truncamiento de ISAPI es POR DÍA: pedir un rango largo
    de una vez hace que el aparato trunque y no haya forma de saber qué
    falta."""
    import requests

    pedidos = []

    def _post(url, json=None, auth=None, timeout=None):
        pedidos.append(json["AcsEventCond"]["startTime"][:10])
        return _RespuestaFalsa({"AcsEvent": {"InfoList": [], "totalMatches": 0}})

    monkeypatch.setattr(requests, "post", _post)

    crear(dispositivo).traer_marcaciones(date(2026, 10, 13), date(2026, 10, 15))

    assert pedidos == ["2026-10-13", "2026-10-14", "2026-10-15"]


# ── La prueba de conexión ────────────────────────────────────────────────────

def test_probar_conexion_identifica_el_aparato(dispositivo, monkeypatch):
    """Devuelve modelo, firmware y número de serie. La serie importa más de
    lo que parece: es el ancla de la unicidad del histórico (Tarea 8), y así
    se puede averiguar sin que nadie la teclee."""
    import requests

    monkeypatch.setattr(requests, "get", lambda *a, **k: _RespuestaFalsa({
        "DeviceInfo": {"model": "DS-K1T671", "firmwareVersion": "V2.3.8",
                       "serialNumber": "SN-REAL-001", "deviceName": "Entrada"}}))

    r = crear(dispositivo).probar_conexion()

    assert r.ok is True
    assert r.detalles["modelo"] == "DS-K1T671"
    assert r.detalles["firmware"] == "V2.3.8"
    assert r.detalles["numero_serie"] == "SN-REAL-001"
    assert r.detalles["latencia_ms"] >= 0


def test_la_prueba_de_conexion_nunca_filtra_la_contrasena(dispositivo, monkeypatch):
    """*Cubre el Review Focus 5.*

    Ni cuando va bien ni cuando va mal. El informe descargable de la Tarea 13
    se construye con esto, y el diseño es explícito: que una credencial
    aparezca en un log, un informe o un volcado es un anti-objetivo."""
    import requests

    monkeypatch.setattr(requests, "get", lambda *a, **k: _RespuestaFalsa({
        "DeviceInfo": {"model": "DS-K1T671", "serialNumber": "SN-REAL-001"}}))
    bien = crear(dispositivo).probar_conexion()

    def _falla(*a, **k):
        raise requests.exceptions.ConnectionError("sin ruta a 10.0.0.1 (admin/secreta123)")

    monkeypatch.setattr(requests, "get", _falla)
    mal = crear(dispositivo).probar_conexion()

    for r in (bien, mal):
        texto = repr(r.a_dict())
        assert "secreta123" not in texto
        assert dispositivo.password_cifrada not in texto


def test_probar_conexion_informa_el_fallo_sin_reventar(dispositivo, monkeypatch):
    """Un aparato caído tiene que producir un resultado con `ok=False` y un
    mensaje, no una excepción: la interfaz necesita algo que mostrar."""
    import requests

    def _falla(*a, **k):
        raise requests.exceptions.Timeout("tarde")

    monkeypatch.setattr(requests, "get", _falla)

    r = crear(dispositivo).probar_conexion()

    assert r.ok is False
    assert r.mensaje
    assert r.detalles["direccion"] == "10.0.0.1"


# ── Listar empleados ─────────────────────────────────────────────────────────

def test_listar_empleados_devuelve_la_forma_del_contrato(dispositivo, monkeypatch):
    """`codigo` y `nombre`, no `employeeNo` y `name`: quien consume el
    contrato no sabe de qué marca es el aparato. Es lo que permitió que
    `sync_empleados` deje de hablar ISAPI."""
    import requests

    paginas = [
        _RespuestaFalsa({"UserInfoSearch": {
            "totalMatches": 2,
            "UserInfo": [{"employeeNo": "1001", "name": "Pérez, Ana"},
                         {"employeeNo": "1002", "name": "  "}]}}),
        _RespuestaFalsa({"UserInfoSearch": {"totalMatches": 2, "UserInfo": []}}),
    ]
    monkeypatch.setattr(requests, "post", lambda *a, **k: paginas.pop(0))

    assert crear(dispositivo).listar_empleados() == [
        {"codigo": "1001", "nombre": "Pérez, Ana"}]


# ── El criterio de aceptación de la fase ─────────────────────────────────────

def test_no_queda_ninguna_referencia_a_device_config():
    """Criterio de aceptación de la Fase 2, literal: «No queda ninguna
    referencia a `DEVICE_IP`, `DEVICE_USER` ni `DEVICE_PASS` en el código ni
    en `.env.example`».

    SE EXCLUYE `alembic/versions/` A PROPÓSITO, y no por comodidad: la
    migración `c3d4e5f6a7b8` lee esas variables del entorno UNA vez, para
    crear el dispositivo heredado con su contraseña ya cifrada y que la
    extracción siga funcionando sin que nadie la vuelva a teclear. Una
    migración ya ejecutada no se puede cambiar, y es historia del esquema, no
    código que hable con un aparato.

    SE ANALIZA EL CÓDIGO, NO EL TEXTO. Un `grep` marcaría también los
    comentarios que explican que `device_config` se borró, y esa prosa es
    justamente lo que hay que conservar para que nadie reintroduzca el
    patrón. Lo que no puede existir es una REFERENCIA: un import del módulo,
    un `os.getenv("DEVICE_IP")` o un uso del nombre como variable.
    """
    import ast

    nombres = {"DEVICE_IP", "DEVICE_USER", "DEVICE_PASS"}
    archivos = [RAIZ / "extractor_hikvision.py"]
    archivos += sorted((RAIZ / "backend").rglob("*.py"))

    encontradas = []
    for archivo in archivos:
        arbol = ast.parse(archivo.read_text(encoding="utf-8"), filename=str(archivo))
        donde = archivo.relative_to(RAIZ)
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Import):
                for alias in nodo.names:
                    if "device_config" in alias.name:
                        encontradas.append(f"{donde}:{nodo.lineno}: import {alias.name}")
            elif isinstance(nodo, ast.ImportFrom):
                if nodo.module and "device_config" in nodo.module:
                    encontradas.append(f"{donde}:{nodo.lineno}: from {nodo.module}")
            elif isinstance(nodo, ast.Name) and nodo.id in nombres:
                encontradas.append(f"{donde}:{nodo.lineno}: nombre {nodo.id}")
            elif isinstance(nodo, ast.Constant) and nodo.value in nombres:
                # Así se leería del entorno: os.getenv("DEVICE_IP").
                encontradas.append(f"{donde}:{nodo.lineno}: cadena {nodo.value!r}")

    assert encontradas == [], "\n".join(encontradas)


def test_env_example_ya_no_define_las_variables_del_aparato():
    """La otra mitad del criterio: `.env.example` no las declara.

    Se ignoran los comentarios, que sí explican qué hacer si vienes de una
    instalación anterior: la migración las necesita UNA vez.
    """
    lineas = (RAIZ / ".env.example").read_text(encoding="utf-8").splitlines()
    declaraciones = [
        l for l in lineas
        if not l.strip().startswith("#")
        and any(l.strip().startswith(n + "=") for n in
                ("DEVICE_IP", "DEVICE_USER", "DEVICE_PASS"))
    ]
    assert declaraciones == []


def test_el_modulo_device_config_ya_no_existe():
    assert not (RAIZ / "backend" / "device_config.py").exists()


def test_la_fachada_sigue_exportando_lo_que_el_sistema_consume():
    """El refactor movió el código, no la interfaz. Lo que otros módulos y
    las pruebas de caracterización importan de `extractor_hikvision` tiene
    que seguir estando, o el refactor habría sido un cambio incompatible
    disfrazado."""
    import extractor_hikvision as ext

    for nombre in ("EVENT_MAP", "AUTH_MINORS", "BATCH_SIZE", "normalize",
                   "parse_events", "save_to_db", "fetch_range", "fetch_day",
                   "main", "DeviceUnavailableError"):
        assert hasattr(ext, nombre), f"la fachada perdió {nombre}"


def test_el_vocabulario_de_la_fachada_es_el_mismo_objeto_que_el_del_adaptador():
    """Reexportado, no copiado. Dos copias de `EVENT_MAP` divergirían y se
    contarían marcas de más o de menos en uno de los dos caminos."""
    import extractor_hikvision as ext

    assert ext.EVENT_MAP is EVENT_MAP
    assert ext.AUTH_MINORS is AUTH_MINORS
    assert ext.DeviceUnavailableError is DeviceUnavailableError
