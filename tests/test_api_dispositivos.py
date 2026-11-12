"""
tests/test_api_dispositivos.py
La API de sedes y dispositivos. Tarea 12 del plan
2026-11-10-plataforma-multibiometrico, que abre la Fase 3.

ESTO ES LO QUE SE PIDIÓ ORIGINALMENTE
«Un administrador da de alta un biométrico, prueba la conexión y extrae
marcaciones sin tocar ningún archivo ni reiniciar nada.» Aquí está la primera
mitad: el alta. La prueba de conexión es la Tarea 13 y las pantallas la 14.

DOS COSAS SE VIGILAN EN CADA RESPUESTA
  1. Que la contraseña no salga NUNCA (Review Focus 5).
  2. Que sin el permiso `gestionar_dispositivos` no se pueda ni mirar.
"""
import pytest
from unittest.mock import patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import get_db
from backend.models import Base

_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_engine)
_Session = sessionmaker(autocommit=False, autoflush=False, bind=_engine)


def _override_get_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def client():
    import backend.database as _db_module
    engine_original = _db_module.engine
    session_original = _db_module.SessionLocal
    _db_module.engine = _engine
    _db_module.SessionLocal = _Session

    with patch("alembic.command.upgrade"), \
         patch("backend.main.start_scheduler"), \
         patch("backend.main.acquire_extraction_lock", return_value=False):
        from backend.main import app
        app.dependency_overrides[get_db] = _override_get_db
        from fastapi.testclient import TestClient
        with TestClient(app, raise_server_exceptions=False) as c:
            yield c
        app.dependency_overrides.clear()

    _db_module.engine = engine_original
    _db_module.SessionLocal = session_original


def _token(client, username, rol_nombre, password="Test1234!"):
    """Un usuario con el rol indicado, y su token."""
    from backend.auth import get_password_hash, init_rbac
    from backend.catalogo_service import init_catalogo
    from backend.models import Rol, Usuario

    db = _Session()
    try:
        init_rbac(db)
        init_catalogo(db)
        if not db.query(Usuario).filter(Usuario.username == username).first():
            rol = db.query(Rol).filter(Rol.nombre == rol_nombre).first()
            db.add(Usuario(username=username,
                           password_hash=get_password_hash(password),
                           rol_id=rol.id, activo=True,
                           requiere_cambio_password=False))
            db.commit()
    finally:
        db.close()

    r = client.post("/api/auth/login",
                    json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def admin(client):
    """Admin: tiene todos los permisos, incluido `gestionar_dispositivos`."""
    return {"Authorization": f"Bearer {_token(client, 'adm_disp', 'Admin')}"}


@pytest.fixture(scope="module")
def sin_permiso(client):
    """Rol Reportes: ver dashboard y generar informes, nada más.

    Es el rol que de verdad existe en el producto, no uno inventado para la
    prueba: comprobar el 403 contra un rol real es lo que demuestra que el
    reparto de permisos tiene sentido.
    """
    return {"Authorization": f"Bearer {_token(client, 'rep_disp', 'Reportes')}"}


@pytest.fixture
def sede(client, admin):
    r = client.post("/api/sedes", headers=admin,
                    json={"nombre": f"Sede {id(client)}-{_siguiente()}"})
    assert r.status_code == 200, r.text
    return r.json()


_contador = [0]


def _siguiente():
    _contador[0] += 1
    return _contador[0]


# ── Permisos ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("metodo, ruta", [
    ("get", "/api/dispositivos"),
    ("get", "/api/sedes"),
    ("get", "/api/tipos-biometrico"),
    ("post", "/api/dispositivos"),
    ("post", "/api/sedes"),
    ("put", "/api/dispositivos/1"),
    ("put", "/api/sedes/1"),
    ("delete", "/api/dispositivos/1"),
    ("delete", "/api/sedes/1"),
])
def test_usuario_sin_permiso_no_puede_tocar_nada_de_dispositivos(
        client, sin_permiso, metodo, ruta):
    """Criterio de aceptación de la Fase 3: «un usuario sin el permiso
    correspondiente no ve ni puede invocar la gestión de dispositivos».

    Se comprueban TODAS las rutas, no una de muestra. Un permiso aplicado a
    la lista pero olvidado en el POST deja la puerta abierta de par en par, y
    es el olvido más fácil de cometer."""
    # `get` y `delete` del cliente no aceptan cuerpo.
    extra = {"json": {}} if metodo in ("post", "put") else {}
    r = getattr(client, metodo)(ruta, headers=sin_permiso, **extra)
    assert r.status_code == 403, f"{metodo.upper()} {ruta} -> {r.status_code}"


def test_sin_token_tampoco(client):
    assert client.get("/api/dispositivos").status_code == 401


# ── La contraseña no sale ────────────────────────────────────────────────────

def test_respuesta_de_dispositivo_no_incluye_password(client, admin, sede):
    """*Cubre el Review Focus 5.*

    No basta con que no venga el claro: tampoco el token cifrado. Publicarlo
    lo regala a cualquiera que pueda leer la respuesta, y entonces la
    seguridad pasa a depender solo de que nadie se lleve la FERNET_KEY.
    """
    r = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision",
        "direccion": "10.0.0.50", "usuario": "admin",
        "password": "secretisima", "numero_serie": f"SN-{_siguiente()}",
    })
    assert r.status_code == 200, r.text
    cuerpo = r.json()

    assert "password" not in cuerpo
    assert "password_cifrada" not in cuerpo
    assert "secretisima" not in r.text
    # Lo que la interfaz necesita saber, y es todo lo que necesita.
    assert cuerpo["tiene_password"] is True

    # Tampoco al listar ni al editar.
    lista = client.get("/api/dispositivos", headers=admin)
    assert "secretisima" not in lista.text

    edicion = client.put(f"/api/dispositivos/{cuerpo['id']}", headers=admin,
                         json={"nombre": "Entrada principal"})
    assert "secretisima" not in edicion.text
    assert "password" not in edicion.json()


def test_un_dispositivo_sin_password_lo_dice(client, admin, sede):
    r = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "direccion": "10.0.0.51",
        "numero_serie": f"SN-{_siguiente()}",
    })
    assert r.json()["tiene_password"] is False


def test_editar_sin_mandar_password_la_conserva(client, admin, sede):
    """Es la diferencia entre «no mandé la contraseña» y «mandé null para
    borrarla». Sin ella, cada edición de la dirección borraría la credencial
    del aparato y la extracción dejaría de funcionar sin motivo aparente."""
    serie = f"SN-{_siguiente()}"
    creado = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "direccion": "10.0.0.52",
        "usuario": "admin", "password": "secretisima", "numero_serie": serie,
    }).json()

    r = client.put(f"/api/dispositivos/{creado['id']}", headers=admin,
                   json={"direccion": "10.0.0.99"})

    assert r.json()["direccion"] == "10.0.0.99"
    assert r.json()["tiene_password"] is True


def test_mandar_password_nula_la_borra(client, admin, sede):
    """Quitar la credencial tiene que ser posible: un aparato puede pasar a
    no requerirla."""
    creado = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "direccion": "10.0.0.53",
        "usuario": "admin", "password": "secretisima",
        "numero_serie": f"SN-{_siguiente()}",
    }).json()

    r = client.put(f"/api/dispositivos/{creado['id']}", headers=admin,
                   json={"password": None})

    assert r.json()["tiene_password"] is False


# ── Tipos de biométrico ──────────────────────────────────────────────────────

def test_tipos_biometrico_devuelve_estado_de_compatibilidad(client, admin):
    """Cada tipo con su estado y su respaldo, para que la interfaz pueda
    advertir antes de que alguien compre."""
    r = client.get("/api/tipos-biometrico", headers=admin)
    assert r.status_code == 200
    por_tipo = {t["tipo"]: t for t in r.json()}

    assert por_tipo["hikvision"]["estado_compatibilidad"] == "verificado"
    assert por_tipo["zkteco_push"]["estado_compatibilidad"] == "sin_verificar"
    assert por_tipo["hikvision"]["notas"]


def test_solo_hikvision_esta_implementado_hoy(client, admin):
    """La columna que impide el anti-objetivo más caro del diseño.

    El catálogo trae las siete vías evaluadas, pero solo una tiene adaptador.
    Sin `implementado`, la interfaz las ofrecería todas como seleccionables y
    un cliente compraría por una compatibilidad que no existe."""
    tipos = client.get("/api/tipos-biometrico", headers=admin).json()

    implementados = {t["tipo"] for t in tipos if t["implementado"]}
    assert implementados == {"hikvision"}
    assert len(tipos) == 7


def test_los_tipos_implementados_declaran_sus_capacidades(client, admin):
    """Es lo que la Tarea 14 consume para dibujar solo lo que aplica."""
    tipos = {t["tipo"]: t for t in
             client.get("/api/tipos-biometrico", headers=admin).json()}

    caps = tipos["hikvision"]["capacidades"]
    assert caps["traer_marcaciones"] is True
    assert caps["probar_conexion"] is True
    assert caps["recibir_empuje"] is False
    # Sin adaptador no hay capacidades que declarar.
    assert tipos["suprema"]["capacidades"] is None


def test_las_marcas_condicionadas_llevan_su_requisito_escrito(client, admin):
    """Suprema necesita BioStar 2 del cliente y Anviz un registro de partner.
    El requisito viaja en la propia fila para que nadie las compre por
    error."""
    tipos = {t["tipo"]: t for t in
             client.get("/api/tipos-biometrico", headers=admin).json()}

    assert "BioStar 2" in tipos["suprema"]["notas"]
    assert "partner" in tipos["anviz"]["notas"]


def test_no_se_puede_dar_de_alta_un_tipo_sin_adaptador(client, admin, sede):
    """El catálogo dice qué se ha evaluado; el registro, qué hay
    implementado. Crear un Suprema haría una fila que falla en la primera
    extracción, y el usuario creería que compró algo compatible."""
    r = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "suprema", "direccion": "10.0.0.60",
    })
    assert r.status_code == 400
    assert "suprema" in r.json()["detail"]


# ── Alta, edición y baja ─────────────────────────────────────────────────────

def test_dar_de_alta_un_dispositivo_sin_tocar_archivos_ni_reiniciar(client, admin, sede):
    """El criterio de la Fase 3, en su forma más directa: una petición HTTP y
    el aparato queda configurado y listo para extraer."""
    serie = f"SN-{_siguiente()}"
    r = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "nombre": "Entrada",
        "direccion": "192.168.1.127", "puerto": 80, "usuario": "admin",
        "password": "clave", "numero_serie": serie,
    })
    assert r.status_code == 200, r.text
    d = r.json()

    assert d["tipo"] == "hikvision"
    assert d["direccion"] == "192.168.1.127"
    assert d["sede"] == sede["nombre"]
    assert d["activo"] is True
    assert d["estado_compatibilidad"] == "sin_verificar"
    assert d["reutilizado"] is False
    # Y aparece en la lista inmediatamente, sin reiniciar nada.
    ids = {x["id"] for x in client.get("/api/dispositivos", headers=admin).json()}
    assert d["id"] in ids


def test_dar_de_alta_una_serie_conocida_reutiliza_la_fila(client, admin, sede):
    """Por la API, la misma regla que sostiene la unicidad del histórico."""
    serie = f"SN-{_siguiente()}"
    cuerpo = {"sede_id": sede["id"], "tipo": "hikvision",
              "direccion": "10.0.0.70", "numero_serie": serie}
    primero = client.post("/api/dispositivos", headers=admin, json=cuerpo).json()

    cuerpo["direccion"] = "10.0.0.71"
    segundo = client.post("/api/dispositivos", headers=admin, json=cuerpo).json()

    assert segundo["id"] == primero["id"]
    assert segundo["reutilizado"] is True
    assert segundo["direccion"] == "10.0.0.71"


def test_no_se_puede_robar_la_serie_de_otro_dispositivo_editando(client, admin, sede):
    """La serie identifica al aparato y ancla la unicidad de su histórico.
    Moverla a otra fila mezclaría dos históricos."""
    a = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "direccion": "10.0.0.80",
        "numero_serie": f"SN-A-{_siguiente()}"}).json()
    b = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "direccion": "10.0.0.81",
        "numero_serie": f"SN-B-{_siguiente()}"}).json()

    r = client.put(f"/api/dispositivos/{b['id']}", headers=admin,
                   json={"numero_serie": a["numero_serie"]})

    assert r.status_code == 400
    assert "serie" in r.json()["detail"].lower()


def test_dar_de_alta_en_una_sede_inexistente_falla(client, admin):
    r = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": 99999, "tipo": "hikvision", "direccion": "10.0.0.90"})
    assert r.status_code == 400


def test_la_baja_es_logica_y_el_dispositivo_sigue_consultable(client, admin, sede):
    """No se borra: los registros de asistencia lo referencian. Deja de
    aparecer en la lista por defecto, pero sigue existiendo con su
    histórico."""
    d = client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "direccion": "10.0.0.91",
        "numero_serie": f"SN-{_siguiente()}"}).json()

    r = client.delete(f"/api/dispositivos/{d['id']}", headers=admin)
    assert r.status_code == 200
    assert r.json()["activo"] is False

    activos = {x["id"] for x in client.get("/api/dispositivos", headers=admin).json()}
    assert d["id"] not in activos

    todos = client.get("/api/dispositivos?incluir_inactivos=true",
                       headers=admin).json()
    assert d["id"] in {x["id"] for x in todos}


def test_dar_de_baja_un_dispositivo_inexistente_es_404(client, admin):
    assert client.delete("/api/dispositivos/99999", headers=admin).status_code == 404


# ── Sedes ────────────────────────────────────────────────────────────────────

def test_crear_una_sede_con_su_zona_horaria(client, admin):
    r = client.post("/api/sedes", headers=admin, json={
        "nombre": f"Lima {_siguiente()}", "direccion": "Av. Ejemplo 123",
        "zona_horaria": "America/Lima"})
    assert r.status_code == 200
    assert r.json()["zona_horaria"] == "America/Lima"


def test_la_sede_nace_con_la_zona_del_producto(client, admin):
    r = client.post("/api/sedes", headers=admin,
                    json={"nombre": f"Default {_siguiente()}"})
    assert r.json()["zona_horaria"] == "America/Bogota"


def test_una_zona_horaria_inventada_se_rechaza(client, admin):
    """§7.5 mete la zona en el cálculo del día. Una mal escrita no haría
    fallar nada visible, pero metería las marcas en el día equivocado en
    cuanto un aparato dejara de informar su desfase."""
    r = client.post("/api/sedes", headers=admin, json={
        "nombre": f"Mala {_siguiente()}", "zona_horaria": "America/Bogotá"})
    assert r.status_code == 400
    assert "zona horaria" in r.json()["detail"]


def test_no_se_admiten_dos_sedes_con_el_mismo_nombre(client, admin):
    nombre = f"Repetida {_siguiente()}"
    assert client.post("/api/sedes", headers=admin,
                       json={"nombre": nombre}).status_code == 200
    r = client.post("/api/sedes", headers=admin, json={"nombre": nombre})
    assert r.status_code == 400


def test_no_se_puede_borrar_una_sede_con_dispositivos(client, admin, sede):
    """Sus marcas quedarían sin sede y el filtro de los informes dejaría de
    funcionar para ellas."""
    client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "direccion": "10.0.0.95",
        "numero_serie": f"SN-{_siguiente()}"})

    r = client.delete(f"/api/sedes/{sede['id']}", headers=admin)

    assert r.status_code == 400
    assert "dispositivo" in r.json()["detail"]


def test_una_sede_vacia_si_se_puede_borrar(client, admin):
    s = client.post("/api/sedes", headers=admin,
                    json={"nombre": f"Vacia {_siguiente()}"}).json()
    assert client.delete(f"/api/sedes/{s['id']}", headers=admin).status_code == 200


def test_la_sede_informa_cuantos_dispositivos_tiene(client, admin, sede):
    client.post("/api/dispositivos", headers=admin, json={
        "sede_id": sede["id"], "tipo": "hikvision", "direccion": "10.0.0.96",
        "numero_serie": f"SN-{_siguiente()}"})

    sedes = {s["id"]: s for s in client.get("/api/sedes", headers=admin).json()}
    assert sedes[sede["id"]]["dispositivos"] == 1


# ══════════════════════════════════════════════════════════════════════════════
#  Prueba de conexión y diagnóstico (Tarea 13)
#
#  El diseño señala el diagnóstico como «el sitio más fácil por donde se
#  escapa una contraseña», y por eso esta sección existe sobre todo para
#  demostrar que no se escapa.
# ══════════════════════════════════════════════════════════════════════════════

class _RespuestaInfo:
    def __init__(self, datos, status=200):
        self._datos, self.status_code = datos, status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests as req
            err = req.exceptions.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err

    def json(self):
        return self._datos


def _aparato_responde(monkeypatch, modelo="DS-K1T671", firmware="V2.3.8",
                      serie="SN-REAL-001"):
    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: _RespuestaInfo({
        "DeviceInfo": {"model": modelo, "firmwareVersion": firmware,
                       "serialNumber": serie}}))


def _aparato_caido(monkeypatch, mensaje="sin ruta"):
    import requests

    def _falla(*a, **k):
        raise requests.exceptions.ConnectionError(mensaje)

    monkeypatch.setattr(requests, "get", _falla)


def _dispositivo(client, admin, sede, **kw):
    cuerpo = {"sede_id": sede["id"], "tipo": "hikvision",
              "direccion": "10.1.0.1", "usuario": "admin",
              "password": "secretisima", "numero_serie": f"SN-{_siguiente()}"}
    cuerpo.update(kw)
    r = client.post("/api/dispositivos", headers=admin, json=cuerpo)
    assert r.status_code == 200, r.text
    return r.json()


# ── La filtración: el criterio de aceptación de la fase ──────────────────────

def test_diagnostico_nunca_contiene_la_password(client, admin, sede, monkeypatch):
    """*Cubre el Review Focus 5.* La prueba que el plan pide por nombre.

    Se comprueba en los DOS caminos, porque el peligroso es el segundo: con
    el aparato caído, el mensaje de error lo escribe una librería que
    incrusta la URL y el contexto de la petición."""
    d = _dispositivo(client, admin, sede)

    _aparato_responde(monkeypatch)
    bien = client.get(f"/api/dispositivos/{d['id']}/diagnostico", headers=admin)
    assert bien.status_code == 200
    assert "secretisima" not in bien.text

    _aparato_caido(monkeypatch)
    mal = client.get(f"/api/dispositivos/{d['id']}/diagnostico", headers=admin)
    assert mal.status_code == 200
    assert "secretisima" not in mal.text


def test_el_diagnostico_redacta_la_credencial_aunque_venga_en_el_error(
        client, admin, sede, monkeypatch):
    """El caso real que motiva la redacción final.

    `requests` y `urllib3` incrustan la URL de la petición en sus mensajes de
    error. Si una URL llevara credenciales embebidas, acabarían en el mensaje
    y de ahí en el informe. Aquí se simula exactamente eso."""
    d = _dispositivo(client, admin, sede)
    _aparato_caido(monkeypatch,
                   "fallo al conectar con http://admin:secretisima@10.1.0.1/ISAPI")

    r = client.get(f"/api/dispositivos/{d['id']}/diagnostico", headers=admin)

    assert "secretisima" not in r.text
    assert "***" in r.text


def test_el_diagnostico_no_publica_ni_el_token_cifrado(client, admin, sede, monkeypatch):
    """Tampoco el cifrado. Regalarlo hace que la seguridad dependa solo de
    que nadie se lleve la FERNET_KEY, y es gratis no darlo."""
    from backend.models import Dispositivo

    d = _dispositivo(client, admin, sede)
    _aparato_responde(monkeypatch)

    db = _Session()
    try:
        cifrada = db.get(Dispositivo, d["id"]).password_cifrada
    finally:
        db.close()

    r = client.get(f"/api/dispositivos/{d['id']}/diagnostico", headers=admin)
    assert cifrada and cifrada not in r.text


def test_la_respuesta_de_probar_tampoco_filtra(client, admin, sede, monkeypatch):
    """La prueba de conexión devuelve JSON, no el informe, y es otro camino
    de salida distinto. Se comprueba aparte a propósito."""
    d = _dispositivo(client, admin, sede)
    _aparato_caido(monkeypatch, "fallo con http://admin:secretisima@10.1.0.1")

    r = client.post(f"/api/dispositivos/{d['id']}/probar", headers=admin)

    assert r.status_code == 200
    assert "secretisima" not in r.text


# ── Qué lleva el informe ─────────────────────────────────────────────────────

def test_el_diagnostico_lleva_lo_que_sirve_para_diagnosticar(
        client, admin, sede, monkeypatch):
    """Tipo, dirección, firmware, latencia y el error si lo hubo. Un informe
    sin esto no sirve para pedir ayuda a nadie."""
    d = _dispositivo(client, admin, sede, direccion="192.168.5.77")
    _aparato_responde(monkeypatch, modelo="DS-K1T671", firmware="V2.3.8")

    texto = client.get(f"/api/dispositivos/{d['id']}/diagnostico",
                       headers=admin).text

    assert "hikvision" in texto
    assert "192.168.5.77" in texto
    assert "DS-K1T671" in texto
    assert "V2.3.8" in texto
    assert "Latencia" in texto
    assert "CORRECTA" in texto
    # El usuario SI va: sin el no se puede diagnosticar un 401, y es la mitad
    # publica del par.
    assert "admin" in texto
    assert "configurada" in texto


def test_el_diagnostico_se_descarga_como_archivo(client, admin, sede, monkeypatch):
    """«Informe de diagnóstico descargable», dice el plan: con nombre de
    archivo, para que el cliente lo pueda adjuntar en un correo."""
    d = _dispositivo(client, admin, sede)
    _aparato_responde(monkeypatch)

    r = client.get(f"/api/dispositivos/{d['id']}/diagnostico", headers=admin)

    assert "attachment" in r.headers["content-disposition"]
    assert f"diagnostico-dispositivo-{d['id']}.txt" in r.headers["content-disposition"]
    assert r.headers["content-type"].startswith("text/plain")


def test_el_diagnostico_de_un_aparato_caido_explica_el_fallo(
        client, admin, sede, monkeypatch):
    d = _dispositivo(client, admin, sede)
    _aparato_caido(monkeypatch, "sin ruta al host")

    texto = client.get(f"/api/dispositivos/{d['id']}/diagnostico",
                       headers=admin).text

    assert "FALLO" in texto
    assert "sin ruta" in texto


# ── Qué se guarda tras probar ────────────────────────────────────────────────

def test_probar_guarda_el_resultado_para_que_la_interfaz_lo_muestre(
        client, admin, sede, monkeypatch):
    """En nulo significa «sin probar», que no es lo mismo que «probado y
    falló». La interfaz necesita distinguirlos."""
    d = _dispositivo(client, admin, sede)
    assert d["ultima_prueba_en"] is None
    assert d["ultima_prueba_ok"] is None

    _aparato_responde(monkeypatch)
    r = client.post(f"/api/dispositivos/{d['id']}/probar", headers=admin).json()

    assert r["dispositivo"]["ultima_prueba_ok"] is True
    assert r["dispositivo"]["ultima_prueba_en"] is not None
    assert r["dispositivo"]["ultima_prueba_mensaje"]


def test_probar_descubre_y_guarda_el_numero_de_serie(client, admin, sede, monkeypatch):
    """La serie ancla la unicidad del histórico (§8.4). Averiguarla sola es
    mejor que pedirle a alguien que la copie de una etiqueta."""
    d = _dispositivo(client, admin, sede, numero_serie=None)
    assert d["numero_serie"] is None

    _aparato_responde(monkeypatch, serie="SN-DESCUBIERTA")
    r = client.post(f"/api/dispositivos/{d['id']}/probar", headers=admin).json()

    assert r["dispositivo"]["numero_serie"] == "SN-DESCUBIERTA"
    assert any("serie detectado" in a for a in r["avisos"])


def test_una_serie_distinta_avisa_y_NO_se_sobrescribe(client, admin, sede, monkeypatch):
    """El caso peligroso, y la razón de que esto no sea automático.

    Si la dirección responde un equipo con otra serie, repuntar la fila a la
    serie nueva re-anclaría el histórico de un aparato al de otro: las marcas
    del viejo pasarían a atribuirse al nuevo. Se avisa y decide una
    persona."""
    serie_original = f"SN-ORIG-{_siguiente()}"
    d = _dispositivo(client, admin, sede, numero_serie=serie_original)

    _aparato_responde(monkeypatch, serie="SN-OTRO-APARATO")
    r = client.post(f"/api/dispositivos/{d['id']}/probar", headers=admin).json()

    assert r["dispositivo"]["numero_serie"] == serie_original
    avisos = " ".join(r["avisos"])
    assert "ATENCIÓN" in avisos
    assert "SN-OTRO-APARATO" in avisos


def test_una_conexion_correcta_sube_a_en_pruebas_pero_nunca_a_verificado(
        client, admin, sede, monkeypatch):
    """Hablar con el aparato no es haberle extraído marcaciones. El criterio
    de la Fase 11 es que nada figure como verificado sin una prueba real que
    lo respalde, y una conexión correcta no lo es."""
    d = _dispositivo(client, admin, sede)
    assert d["estado_compatibilidad"] == "sin_verificar"

    _aparato_responde(monkeypatch)
    r = client.post(f"/api/dispositivos/{d['id']}/probar", headers=admin).json()

    assert r["dispositivo"]["estado_compatibilidad"] == "en_pruebas"


def test_un_fallo_no_cambia_el_estado_de_compatibilidad(client, admin, sede, monkeypatch):
    d = _dispositivo(client, admin, sede)
    _aparato_caido(monkeypatch)

    r = client.post(f"/api/dispositivos/{d['id']}/probar", headers=admin).json()

    assert r["resultado"]["ok"] is False
    assert r["dispositivo"]["estado_compatibilidad"] == "sin_verificar"


# ── Permisos y casos borde ───────────────────────────────────────────────────

@pytest.mark.parametrize("metodo, sufijo", [
    ("post", "probar"),
    ("get", "diagnostico"),
])
def test_sin_permiso_no_se_puede_probar_ni_diagnosticar(
        client, sin_permiso, metodo, sufijo):
    """El diagnóstico revela la topología de la red del cliente, así que
    exige el mismo permiso que la gestión."""
    r = getattr(client, metodo)(f"/api/dispositivos/1/{sufijo}",
                                headers=sin_permiso)
    assert r.status_code == 403


def test_probar_un_dispositivo_inexistente_falla_claro(client, admin):
    r = client.post("/api/dispositivos/99999/probar", headers=admin)
    assert r.status_code == 400
    assert "99999" in r.json()["detail"]
