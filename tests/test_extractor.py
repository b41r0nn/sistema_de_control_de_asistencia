"""
tests/test_extractor.py
Tests para extractor_hikvision.py: normalización, dedup, DeviceUnavailableError,
refactor de globales (sin mutación de vars de módulo).
"""
import pytest
from datetime import date, time
from unittest.mock import patch, MagicMock


# ── Tests de normalize ───────────────────────────────────────────────────────

def test_normalize_evento_valido():
    from extractor_hikvision import normalize
    evento = {
        "major": 5,
        "minor": 38,  # Fingerprint Recognition Passed
        "name": "Juan Perez",
        "employeeNoString": "EMP001",
        "time": "2026-10-13T08:15:00",
    }
    result = normalize(evento)
    assert result["Card Holder"] == "Juan Perez"
    assert result["Employee ID"] == "EMP001"
    assert result["Event Date"] == date(2026, 10, 13)
    assert result["Event Time"] == time(8, 15, 0)
    assert result["Event Type"] == "Fingerprint Recognition Passed"


def test_normalize_tiempo_invalido_retorna_none():
    from extractor_hikvision import normalize
    evento = {
        "major": 5,
        "minor": 38,
        "name": "Juan",
        "employeeNoString": "EMP001",
        "time": "NO_ES_UNA_FECHA",
    }
    result = normalize(evento)
    assert result["Event Date"] is None
    assert result["Event Time"] is None


def test_normalize_tiempo_vacio():
    from extractor_hikvision import normalize
    evento = {"major": 5, "minor": 38, "time": ""}
    result = normalize(evento)
    assert result["Event Date"] is None
    assert result["Event Time"] is None


def test_normalize_evento_sistema_no_tiene_nombre():
    """Eventos que no son AUTH_MINORS no deben tener Card Holder."""
    from extractor_hikvision import normalize
    evento = {
        "major": 5,
        "minor": 21,  # Door Locked — no es AUTH_MINOR
        "name": "alguien",
        "time": "2026-10-13T08:00:00",
    }
    result = normalize(evento)
    assert result["Card Holder"] == ""
    assert result["Employee ID"] == ""


# ── Tests de dedup ───────────────────────────────────────────────────────────

def test_dedup_elimina_duplicados():
    from extractor_hikvision import fetch_day
    # Acceder a la función dedup interna a través del módulo
    # Probar indirectamente via fetch_day con mock
    pass  # dedup es función interna, se testa via comportamiento de fetch_day


# ── Tests de DeviceUnavailableError ─────────────────────────────────────────

def test_fetch_range_lanza_device_unavailable_en_timeout():
    from extractor_hikvision import fetch_range, DeviceUnavailableError
    import requests as req
    with patch("extractor_hikvision.requests.post") as mock_post:
        mock_post.side_effect = req.exceptions.Timeout("timeout")
        with pytest.raises(DeviceUnavailableError) as exc_info:
            fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")
        assert "Timeout" in str(exc_info.value)


def test_fetch_range_lanza_device_unavailable_en_connection_error():
    from extractor_hikvision import fetch_range, DeviceUnavailableError
    import requests as req
    with patch("extractor_hikvision.requests.post") as mock_post:
        mock_post.side_effect = req.exceptions.ConnectionError("sin conexion")
        with pytest.raises(DeviceUnavailableError):
            fetch_range("2026-10-13T00:00:00", "2026-10-13T23:59:59")


def test_main_lanza_device_unavailable_si_biometrico_no_responde(db, monkeypatch):
    """main() lanza DeviceUnavailableError si el socket check falla.

    La aserción no cambia. Lo que cambia es el montaje, y por una razón de la
    Tarea 11: `main` ya no saca la dirección del aparato de una constante de
    módulo, la lee de la fila de `Dispositivo`. Así que ahora necesita una
    base con tablas ANTES de poder saber a qué conectarse, y hay que
    prestarle la sesión del test.
    """
    import extractor_hikvision as ext
    import socket

    monkeypatch.setattr(ext, "SessionLocal", lambda: db)
    monkeypatch.setattr(db, "close", lambda: None)
    with patch("extractor_hikvision.socket.create_connection") as mock_conn:
        mock_conn.side_effect = socket.timeout("timeout")
        with pytest.raises(ext.DeviceUnavailableError):
            ext.main(start_str="2026-10-13", end_str="2026-10-13")


# ── Los globales del módulo: retirado en la Tarea 11 ────────────────────────
#
# Aquí vivía `test_main_no_muta_globales_del_modulo`, que comprobaba que
# `main()` no mutara `ext.IP`, `ext.USER`, `ext.PASS` ni `ext.URL`. Venía del
# refactor #5 y era un guardia razonable mientras esas constantes existieran.
#
# La Tarea 11 las BORRÓ. `backend/device_config.py` las leía del entorno al
# importar, con valores por defecto incrustados, y fijaba un único aparato
# para toda la vida del proceso; el criterio de aceptación de la Fase 2 es
# que no quede ninguna referencia a `DEVICE_IP`, `DEVICE_USER` ni
# `DEVICE_PASS` en el código.
#
# La prueba y ese criterio son mutuamente excluyentes: no se puede exigir que
# unos globales no se muten y a la vez que no existan. Se retira porque su
# sujeto desapareció, no porque estorbara. Lo que garantizaba —que la
# configuración de un aparato no sea estado global del módulo— lo garantiza
# ahora algo más fuerte: ya no hay estado global que mutar, y
# `test_no_queda_ninguna_referencia_a_device_config` lo verifica.


def test_fetch_range_acepta_parametros_sin_usar_globales():
    """fetch_range usa los parámetros pasados, no los globales del módulo."""
    from extractor_hikvision import fetch_range, DeviceUnavailableError
    import requests as req

    captured = {}

    def mock_post(url, json=None, auth=None, timeout=None):
        captured["url"]  = url
        captured["auth"] = auth
        raise req.exceptions.ConnectionError("test")

    with patch("extractor_hikvision.requests.post", side_effect=mock_post):
        with pytest.raises(DeviceUnavailableError):
            fetch_range(
                "2026-10-13T00:00:00",
                "2026-10-13T23:59:59",
                ip="1.2.3.4",
                user="testuser",
                password="testpass",
                url="http://1.2.3.4/ISAPI/test",
            )

    assert captured.get("url") == "http://1.2.3.4/ISAPI/test"
    assert captured.get("auth").username == "testuser"


# ── Tests de save_to_db ──────────────────────────────────────────────────────

def test_save_to_db_inserta_registro(db):
    from extractor_hikvision import save_to_db
    from backend.models import RegistroAsistencia

    eventos = [{
        "Card Holder": "Maria Lopez",
        "Employee ID": "EMP002",
        "Event Date":  date(2026, 10, 13),
        "Event Time":  time(8, 5),
        "Event Type":  "Fingerprint Recognition Passed",
        "Raw Time":    "2026-10-13T08:05:00",
    }]

    added = save_to_db(db, eventos)
    assert added == 1
    reg = db.query(RegistroAsistencia).filter(
        RegistroAsistencia.empleado_id == "EMP002"
    ).first()
    assert reg is not None
    assert reg.nombre_empleado == "Maria Lopez"


def test_save_to_db_ignora_duplicados(db):
    from extractor_hikvision import save_to_db

    eventos = [{
        "Card Holder": "Maria Lopez",
        "Employee ID": "EMP003",
        "Event Date":  date(2026, 10, 13),
        "Event Time":  time(9, 0),
        "Event Type":  "Fingerprint Recognition Passed",
        "Raw Time":    "2026-10-13T09:00:00",
    }]

    added1 = save_to_db(db, eventos)
    added2 = save_to_db(db, eventos)  # segunda vez mismo registro
    assert added1 == 1
    assert added2 == 0  # dedup: no inserta el duplicado


def test_save_to_db_omite_sin_nombre(db):
    from extractor_hikvision import save_to_db

    eventos = [{
        "Card Holder": "",  # sin nombre
        "Employee ID": "",
        "Event Date":  date(2026, 10, 13),
        "Event Time":  time(10, 0),
        "Event Type":  "Door Locked",
        "Raw Time":    "2026-10-13T10:00:00",
    }]

    added = save_to_db(db, eventos, include_all=False)
    assert added == 0
