"""
tests/test_modelos_dispositivo.py
Modelos de sede, catálogo de modelos y dispositivo (Tareas 3 y 4 del plan
2026-11-10-plataforma-multibiometrico).

Esta tarea es ADITIVA: no toca el núcleo ni la identidad del empleado. Lo que
se fija aquí es que la configuración del aparato pueda vivir en base de datos
y que el catálogo de compatibilidad no pueda mentir sobre lo que se ha
probado, que es el anti-objetivo más caro del diseño («prometer marcas no
verificadas como si lo estuvieran»).
"""
import pytest
from sqlalchemy.exc import IntegrityError

from backend.models import Sede, CatalogoModelo
from backend.catalogo_service import (
    CATALOGO_MODELOS,
    ESTADOS_COMPATIBILIDAD,
    init_catalogo,
)


# ── Sede ─────────────────────────────────────────────────────────────────────

def test_sede_por_defecto_usa_zona_bogota(db):
    """La zona horaria de la sede NO es decorativa: §7.5 del diseño la mete en
    el cálculo del día. El valor por defecto es el del único cliente que hay
    hoy, para que una instalación existente migre sin tener que declararla."""
    s = Sede(nombre="Principal")
    db.add(s)
    db.commit()
    assert s.zona_horaria == "America/Bogota"


def test_sede_acepta_una_zona_horaria_distinta(db):
    """Una empresa con sede fuera de Colombia debe poder declararlo. Si esto
    no funcionara, el producto solo serviría para un país."""
    s = Sede(nombre="Lima", direccion="Av. Ejemplo 123", zona_horaria="America/Lima")
    db.add(s)
    db.commit()
    assert s.zona_horaria == "America/Lima"


def test_sede_no_admite_dos_sedes_con_el_mismo_nombre(db):
    """El nombre es lo que el administrador ve en el selector al dar de alta un
    dispositivo. Dos sedes homónimas hacen imposible saber a cuál se asigna un
    aparato, y la sede determina la zona horaria de sus marcaciones."""
    db.add(Sede(nombre="Principal"))
    db.commit()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(Sede(nombre="Principal"))


def test_sede_exige_nombre(db):
    """Una sede sin nombre no es seleccionable en ninguna interfaz."""
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(Sede())


# ── CatalogoModelo: el estado no puede mentir ────────────────────────────────

def test_los_tres_estados_de_compatibilidad_son_exactamente_estos():
    """Taxonomía cerrada. La matriz pública de la Fase 11 distingue estos tres
    y ningún otro; añadir un cuarto estado («compatible», «deberia
    funcionar»...) es la forma más fácil de prometer lo que no se probó."""
    assert ESTADOS_COMPATIBILIDAD == ("verificado", "en_pruebas", "sin_verificar")


@pytest.mark.parametrize("estado", ["verificado", "en_pruebas", "sin_verificar"])
def test_catalogo_admite_los_tres_estados_conocidos(db, estado):
    m = CatalogoModelo(marca="Marca", tipo="tipo_x", modelo="M-1", estado=estado)
    db.add(m)
    db.commit()
    assert m.estado == estado


def test_catalogo_rechaza_un_estado_desconocido(db):
    """La restricción vive en la BASE DE DATOS, no solo en el código: un
    script, una migración o una consulta a mano tienen que chocar igual."""
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(CatalogoModelo(marca="Marca", tipo="tipo_x", modelo="M-1",
                                  estado="compatible"))


def test_catalogo_por_defecto_es_sin_verificar(db):
    """Si alguien añade una fila sin declarar el estado, el valor seguro es el
    pesimista. Que el descuido se lea como «sin verificar» y nunca como
    «verificado» es la diferencia entre una venta devuelta y una no hecha."""
    m = CatalogoModelo(marca="Marca", tipo="tipo_x", modelo="M-1")
    db.add(m)
    db.commit()
    assert m.estado == "sin_verificar"


# ── Semilla del catálogo ─────────────────────────────────────────────────────

def test_la_semilla_solo_marca_verificado_lo_probado_contra_un_aparato_real():
    """Criterio de aceptación de la Fase 11, adelantado a la semilla: «ningún
    modelo figura como verificado sin una prueba real que lo respalde».

    Hoy eso solo lo cumple Hikvision por ISAPI, en explotación diaria en
    REDIHOS (docs/INTEGRACIONES.md §1). Toda fila verificada debe además
    declarar en `notas` qué la respalda."""
    verificados = [m for m in CATALOGO_MODELOS if m["estado"] == "verificado"]
    assert [m["marca"] for m in verificados] == ["Hikvision"]
    for m in verificados:
        assert m.get("notas"), f"{m['marca']} verificado sin evidencia escrita"


def test_la_semilla_no_declara_modelo_ni_firmware_que_no_se_conozcan():
    """Una fila que dijera «Hikvision DS-K1T671 verificado» sin haberlo
    comprobado promete un modelo concreto. Mientras no se sepa cuál es el
    aparato de REDIHOS, `modelo` y `firmware` van en nulo: la fila habla de la
    marca y su protocolo, no de un equipo que nadie ha identificado."""
    for m in CATALOGO_MODELOS:
        if m["estado"] != "verificado":
            continue
        assert m["modelo"] is None
        assert m["firmware"] is None


def test_la_semilla_cubre_las_marcas_evaluadas_en_el_diseno():
    """Las siete vías que el diseño ordena atacar (§6, orden de ataque), para
    que la interfaz de la Tarea 12 pueda ofrecerlas con su estado desde el
    primer día en vez de aparecer vacía."""
    tipos = {m["tipo"] for m in CATALOGO_MODELOS}
    assert tipos == {
        "hikvision", "zkteco_push", "zkteco_pull", "essl",
        "dahua", "suprema", "anviz",
    }


def test_la_semilla_declara_el_requisito_de_las_marcas_condicionadas():
    """Suprema necesita BioStar 2 del cliente y Anviz un registro de partner
    (§5, R2 y R3). El anti-objetivo dice que nadie debe comprarlas por error,
    así que el requisito viaja en la propia fila, no en un documento aparte."""
    por_tipo = {m["tipo"]: m for m in CATALOGO_MODELOS}
    assert "BioStar 2" in por_tipo["suprema"]["notas"]
    assert "partner" in por_tipo["anviz"]["notas"]


def test_init_catalogo_siembra_el_catalogo(db):
    creados = init_catalogo(db)
    assert creados == len(CATALOGO_MODELOS)
    assert db.query(CatalogoModelo).count() == len(CATALOGO_MODELOS)


def test_init_catalogo_es_idempotente(db):
    """Se llama en cada arranque, como `init_rbac`. Dos arranques no pueden
    duplicar el catálogo."""
    init_catalogo(db)
    creados = init_catalogo(db)
    assert creados == 0
    assert db.query(CatalogoModelo).count() == len(CATALOGO_MODELOS)


def test_init_catalogo_no_pisa_un_estado_observado_a_mano(db):
    """Si durante la campaña de pruebas alguien marca una marca como «en
    pruebas» desde la interfaz, el arranque siguiente NO debe devolverla a
    «sin verificar». La semilla crea lo que falta; no reescribe lo que hay."""
    init_catalogo(db)
    fila = db.query(CatalogoModelo).filter_by(tipo="dahua").one()
    fila.estado = "en_pruebas"
    db.commit()

    init_catalogo(db)

    assert db.query(CatalogoModelo).filter_by(tipo="dahua").one().estado == "en_pruebas"
