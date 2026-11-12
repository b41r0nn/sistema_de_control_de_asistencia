"""
tests/test_extraccion_multidispositivo.py
La orquestación sobre varios dispositivos. Tarea 15 del plan
2026-11-10-plataforma-multibiometrico, que abre la Fase 4.

LO QUE ESTA FASE EXISTE PARA GARANTIZAR
Un biométrico apagado en una sede no puede impedir que se extraigan los de
las demás. Hasta aquí la extracción era de un solo aparato y su fallo abortaba
todo. Aquí el fallo de uno se aísla: se reporta, y los demás siguen.
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from backend.adaptadores import (
    Capacidades, Descarte, Marcacion, ResultadoMarcaciones, TipoMarcacion,
    AdaptadorBase, registrar,
)
from backend.extraccion_service import (
    ResumenExtraccion, extraer_todos, guardar_resultado,
)
from backend.adaptadores.hikvision import DeviceUnavailableError
from backend.models import Dispositivo, Empleado, EmpleadoCredencial, RegistroAsistencia, Sede

BOGOTA = timezone(timedelta(hours=-5))


# ── Un adaptador de laboratorio, programable por dispositivo ─────────────────

_GUION = {}   # numero_serie -> lo que su adaptador devuelve o levanta


class AdaptadorGuionado(AdaptadorBase):
    """Devuelve lo que `_GUION` tenga para el número de serie del aparato, o
    levanta la excepción programada. Permite montar tres dispositivos con
    comportamientos distintos sin tocar la red."""
    TIPO = "guionado"
    CAPACIDADES = Capacidades(traer_marcaciones=True, probar_conexion=True)

    def _traer_marcaciones(self, desde, hasta):
        guion = _GUION.get(self.dispositivo.numero_serie)
        if isinstance(guion, Exception):
            raise guion
        return guion if guion is not None else ResultadoMarcaciones()

    def _probar_conexion(self):
        from backend.adaptadores import ResultadoPrueba
        return ResultadoPrueba(ok=True, mensaje="ok")


class AdaptadorSoloEmpuje(AdaptadorBase):
    TIPO = "guionado_push"
    CAPACIDADES = Capacidades(recibir_empuje=True)

    def _recibir_empuje(self, carga):
        return ResultadoMarcaciones()


registrar("guionado", AdaptadorGuionado)
registrar("guionado_push", AdaptadorSoloEmpuje)


@pytest.fixture(autouse=True)
def _limpiar_guion():
    _GUION.clear()
    yield
    _GUION.clear()


@pytest.fixture
def sede(db):
    s = Sede(nombre="Principal", zona_horaria="America/Bogota")
    db.add(s)
    db.commit()
    return s


def _dispositivo(db, sede, serie, tipo="guionado", nombre=None):
    d = Dispositivo(sede_id=sede.id, tipo=tipo, direccion=f"10.0.0.{serie[-1]}",
                    numero_serie=serie, nombre=nombre or f"Aparato {serie}")
    db.add(d)
    db.commit()
    return d


def _marca(codigo="1001", hora="08:00:00", tipo=TipoMarcacion.AUTENTICACION_VALIDA,
           nombre="Pérez, Ana", dia="2026-10-13"):
    return Marcacion(
        codigo_en_equipo=codigo,
        instante=datetime.fromisoformat(f"{dia}T{hora}-05:00"),
        tipo=tipo,
        crudo="Fingerprint Recognition Passed",
        nombre_reportado=nombre,
    )


# ── Aislamiento de fallos: el corazón de la tarea ────────────────────────────

def test_un_dispositivo_caido_no_tumba_el_lote(db, sede):
    """*Cubre el Review Focus 4.*

    Tres dispositivos, el del medio apagado. Esperado: la extracción termina,
    reporta el fallo del apagado, y guarda las marcaciones de los otros dos.
    Antes de esta tarea, el aparato caído habría abortado todo."""
    a = _dispositivo(db, sede, "SN-A")
    caido = _dispositivo(db, sede, "SN-B")
    c = _dispositivo(db, sede, "SN-C")

    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001")])
    _GUION["SN-B"] = DeviceUnavailableError("SN-B no responde")
    _GUION["SN-C"] = ResultadoMarcaciones(marcaciones=[_marca("2002", nombre="Gómez, Luis")])

    resumen = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert resumen.guardadas == 2
    assert list(resumen.fallidos) == [caido.id]
    assert "no responde" in resumen.fallidos[caido.id]
    # Las marcas de los dos sanos están en la base.
    assert db.query(RegistroAsistencia).filter_by(dispositivo_id=a.id).count() == 1
    assert db.query(RegistroAsistencia).filter_by(dispositivo_id=c.id).count() == 1
    assert db.query(RegistroAsistencia).filter_by(dispositivo_id=caido.id).count() == 0


def test_lo_guardado_antes_del_fallo_se_conserva(db, sede):
    """El commit es por dispositivo. Si el tercero falla, lo del primero y el
    segundo ya está persistido: un fallo tardío no revierte lo ganado."""
    _dispositivo(db, sede, "SN-A")
    _dispositivo(db, sede, "SN-B")
    _dispositivo(db, sede, "SN-C")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001")])
    _GUION["SN-B"] = ResultadoMarcaciones(marcaciones=[_marca("2002", nombre="Luis")])
    _GUION["SN-C"] = DeviceUnavailableError("cae al final")

    resumen = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert resumen.guardadas == 2
    assert db.query(RegistroAsistencia).count() == 2


def test_todos_los_dispositivos_caidos_no_lanza_excepcion(db, sede):
    """Ni siquiera con todos caídos revienta: devuelve un resumen con todos en
    `fallidos`. Es el llamador quien decide no avanzar `ultima_extraccion`."""
    _dispositivo(db, sede, "SN-A")
    _dispositivo(db, sede, "SN-B")
    _GUION["SN-A"] = DeviceUnavailableError("a")
    _GUION["SN-B"] = DeviceUnavailableError("b")

    resumen = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert resumen.guardadas == 0
    assert len(resumen.fallidos) == 2
    assert resumen.hubo_fallos


def test_sin_dispositivos_activos_es_un_resumen_vacio(db, sede):
    """Una instalación nueva que aún no dio de alta su aparato no es un error:
    no hay nada que extraer."""
    resumen = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))
    assert resumen.guardadas == 0
    assert not resumen.hubo_fallos


def test_un_dispositivo_inactivo_no_se_consulta(db, sede):
    """La baja es lógica: un aparato dado de baja no se extrae, pero su
    histórico sigue atribuido."""
    activo = _dispositivo(db, sede, "SN-A")
    inactivo = _dispositivo(db, sede, "SN-B")
    inactivo.activo = False
    db.commit()
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001")])
    _GUION["SN-B"] = DeviceUnavailableError("no debería consultarse")

    resumen = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert resumen.guardadas == 1
    assert inactivo.id not in resumen.fallidos


def test_un_aparato_de_solo_empuje_se_omite_sin_ser_un_fallo(db, sede):
    """Un ZKTeco por empuje no se consulta: entrega por su cuenta. Omitirlo es
    correcto; marcarlo como fallo sería ruido."""
    _dispositivo(db, sede, "SN-PUSH", tipo="guionado_push")
    _dispositivo(db, sede, "SN-A")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001")])

    resumen = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert resumen.guardadas == 1
    assert not resumen.hubo_fallos


# ── Qué se persiste y qué no ─────────────────────────────────────────────────

def test_cada_marca_se_guarda_con_su_dispositivo(db, sede):
    """El dato que da sentido a todo: de qué aparato vino cada marca. Sin él,
    dos personas con el mismo código en equipos distintos se mezclarían."""
    a = _dispositivo(db, sede, "SN-A")
    b = _dispositivo(db, sede, "SN-B")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001", hora="08:00:00")])
    _GUION["SN-B"] = ResultadoMarcaciones(marcaciones=[_marca("1001", hora="09:00:00", nombre="Otro")])

    extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    # El mismo código 1001 en dos aparatos son DOS filas distintas, cada una
    # con su dispositivo_id. La restricción por serie (Tarea 8) lo permite.
    assert db.query(RegistroAsistencia).filter_by(empleado_id="1001").count() == 2
    assert db.query(RegistroAsistencia).filter_by(dispositivo_id=a.id).count() == 1
    assert db.query(RegistroAsistencia).filter_by(dispositivo_id=b.id).count() == 1


def test_el_dispositivo_id_nunca_es_nulo_en_el_camino_nuevo(db, sede):
    """La razón por la que este camino podría, algún día, permitir que
    `dispositivo_id` sea NOT NULL: nunca escribe un nulo."""
    _dispositivo(db, sede, "SN-A")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001")])

    extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert db.query(RegistroAsistencia).filter(
        RegistroAsistencia.dispositivo_id.is_(None)).count() == 0


def test_solo_las_autenticaciones_validas_se_guardan(db, sede):
    """Una autenticación fallida NO entra en `registros_asistencia`. Si
    entrara, podría volverse la «primera marca del día» de alguien y falsear
    su tardanza, porque los informes no filtran por tipo de evento."""
    _dispositivo(db, sede, "SN-A")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[
        _marca("1001", hora="08:00:00", tipo=TipoMarcacion.AUTENTICACION_VALIDA),
        _marca("1001", hora="07:50:00", tipo=TipoMarcacion.AUTENTICACION_FALLIDA),
    ])

    extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    filas = db.query(RegistroAsistencia).all()
    assert len(filas) == 1
    assert filas[0].hora.hour == 8   # la válida, no la fallida de las 7:50


def test_los_descartes_se_informan_y_no_se_guardan(db, sede):
    """§7.4.1: una marca con hora ilegible ya no se guarda con fecha NULL. Es
    un descarte informado, visible en el resumen, fuera de la base."""
    _dispositivo(db, sede, "SN-A")
    _GUION["SN-A"] = ResultadoMarcaciones(
        marcaciones=[_marca("1001")],
        descartes=[Descarte(crudo="2026-13-45T99:00:00", motivo="marca de tiempo ilegible")],
    )

    resumen = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert resumen.guardadas == 1
    assert resumen.descartadas == 1
    assert resumen.descartes[0].motivo == "marca de tiempo ilegible"
    # Nada con fecha NULL en la base.
    assert db.query(RegistroAsistencia).filter(
        RegistroAsistencia.fecha.is_(None)).count() == 0


def test_reextraer_el_mismo_rango_no_duplica(db, sede):
    """La extracción periódica corre cada hora. Reextraer el mismo día no
    puede duplicar: lo impide la restricción por `(dispositivo, código, fecha,
    hora)` y el pre-chequeo."""
    _dispositivo(db, sede, "SN-A")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001")])

    extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))
    resumen2 = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert resumen2.guardadas == 0
    assert db.query(RegistroAsistencia).count() == 1


def test_la_marca_se_guarda_en_la_hora_de_pared_de_la_sede(db, sede):
    """El instante llega con zona; se parte en fecha y hora en la zona de la
    SEDE. Para REDIHOS (aparato -05:00, sede America/Bogota) es idéntico a la
    hora que marcó el aparato: ni un dígito cambia."""
    _dispositivo(db, sede, "SN-A")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001", hora="07:52:10")])

    extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    fila = db.query(RegistroAsistencia).one()
    assert fila.fecha == date(2026, 10, 13)
    assert fila.hora.hour == 7 and fila.hora.minute == 52 and fila.hora.second == 10


def test_actualiza_la_ultima_marcacion_del_dispositivo(db, sede):
    """La interfaz muestra «última marcación» por aparato; sirve para ver de
    un vistazo cuál dejó de reportar."""
    d = _dispositivo(db, sede, "SN-A")
    assert d.ultima_marcacion is None
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[
        _marca("1001", hora="08:00:00"), _marca("1001", hora="17:30:00")])

    extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    db.refresh(d)
    assert d.ultima_marcacion is not None
    assert d.ultima_marcacion.hour == 17   # la más tardía


def test_el_nombre_del_aparato_viaja_para_la_reconciliacion(db, sede):
    """`nombre_reportado` se guarda en `nombre_empleado`, para que la pantalla
    de reconciliación muestre a quién llama el aparato."""
    _dispositivo(db, sede, "SN-A")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("9999", nombre="Desconocido")])

    extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    fila = db.query(RegistroAsistencia).one()
    assert fila.nombre_empleado == "Desconocido"
    assert fila.empleado_id == "9999"


# ── El resumen que ve el llamador ────────────────────────────────────────────

def test_el_resumen_desglosa_por_dispositivo(db, sede):
    a = _dispositivo(db, sede, "SN-A")
    b = _dispositivo(db, sede, "SN-B")
    _GUION["SN-A"] = ResultadoMarcaciones(marcaciones=[_marca("1001"), _marca("1002", hora="09:00:00", nombre="Luis")])
    _GUION["SN-B"] = ResultadoMarcaciones(marcaciones=[_marca("3003", nombre="Carla")])

    resumen = extraer_todos(db, date(2026, 10, 13), date(2026, 10, 13))

    assert resumen.por_dispositivo[a.id]["guardadas"] == 2
    assert resumen.por_dispositivo[b.id]["guardadas"] == 1
