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

from backend.models import Sede, CatalogoModelo, Dispositivo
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


# ═════════════════════════════════════════════════════════════════════════════
# Dispositivo (Tarea 4)
#
# Es la tarea que toca secretos. El Review Focus 5 del plan dice que la
# contraseña del dispositivo no debe aparecer NUNCA: ni en la base de datos,
# ni al serializar el modelo, ni en un log, ni en el informe de diagnóstico.
# Las dos últimas vías son de la Tarea 13; aquí se cierran las dos primeras.
# ═════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def sede(db):
    s = Sede(nombre="Principal")
    db.add(s)
    db.commit()
    return s


def _dispositivo(sede, **kw):
    datos = dict(sede_id=sede.id, tipo="hikvision", direccion="10.0.0.1",
                 usuario="admin")
    datos.update(kw)
    return Dispositivo(**datos)


# ── La contraseña ────────────────────────────────────────────────────────────

def test_password_no_se_guarda_en_claro(db, sede):
    """*Cubre el Review Focus 5.*

    La propiedad `password` cifra al asignar y descifra al leer, reutilizando
    el `crypto_service` que ya existe. Lo que queda en la columna es un token
    Fernet, no la contraseña."""
    d = _dispositivo(sede)
    d.password = "secreta123"
    db.add(d)
    db.commit()

    assert d.password_cifrada != "secreta123"
    assert "secreta123" not in str(d.password_cifrada)
    assert d.password == "secreta123"


def test_password_sigue_cifrada_al_releerla_de_la_base(db, sede):
    """La vuelta completa: lo que se guardó se puede descifrar en otra sesión,
    y la fila cruda de la base NO contiene la contraseña. Sin esto, el cifrado
    podría estar ocurriendo solo en memoria."""
    from sqlalchemy import text

    d = _dispositivo(sede)
    d.password = "secreta123"
    db.add(d)
    db.commit()
    disp_id = d.id
    db.expunge_all()

    fila = db.execute(
        text("SELECT password_cifrada FROM dispositivos WHERE id = :i"),
        {"i": disp_id},
    ).scalar_one()
    assert "secreta123" not in fila

    reciente = db.get(Dispositivo, disp_id)
    assert reciente.password == "secreta123"


def test_la_password_en_claro_no_aparece_en_ninguna_representacion(db, sede):
    """*Cubre el Review Focus 5.*

    Esta es la prueba sutil, y la que el plan pide bajo el nombre de
    «serializar». Las vías reales por las que una credencial se escapa no son
    la columna, que ya está cifrada: son `repr()` —que acaba en los logs y en
    cada traceback—, `str()`, y el `__dict__` de la instancia, que es lo que
    recorre cualquier serializador ingenuo."""
    d = _dispositivo(sede)
    d.password = "secretisima"
    db.add(d)
    db.commit()

    assert "secretisima" not in repr(d)
    assert "secretisima" not in str(d)
    for valor in vars(d).values():
        assert "secretisima" not in str(valor)


def test_el_repr_identifica_el_dispositivo_sin_filtrar_nada(db, sede):
    """El `repr` tiene que servir para depurar —si no, nadie lo usa y se
    inventan logs peores— pero solo con lo que no es secreto."""
    d = _dispositivo(sede, numero_serie="SN-001")
    d.password = "secretisima"
    db.add(d)
    db.commit()

    texto = repr(d)
    assert "hikvision" in texto
    assert "10.0.0.1" in texto
    assert "SN-001" in texto
    assert "secretisima" not in texto
    # Tampoco el token cifrado: no es secreto, pero ensucia el log y no
    # aporta nada a quien depura.
    assert str(d.password_cifrada) not in texto


def test_un_dispositivo_sin_password_es_valido(db, sede):
    """Un ZKTeco por empuje no tiene credenciales que consultar: es el aparato
    el que llama. Leer la contraseña de un dispositivo que no la tiene
    devuelve None, no revienta."""
    d = _dispositivo(sede, tipo="zkteco_push", usuario=None)
    db.add(d)
    db.commit()

    assert d.password_cifrada is None
    assert d.password is None


def test_asignar_none_borra_la_password(db, sede):
    """Quitar la credencial de un dispositivo tiene que ser posible, y tiene
    que dejar la columna en nulo, no un token que cifra la cadena 'None'."""
    d = _dispositivo(sede)
    d.password = "secreta123"
    db.add(d)
    db.commit()

    d.password = None
    db.commit()

    assert d.password_cifrada is None
    assert d.password is None


def test_asignar_cadena_vacia_no_deja_un_token_cifrado(db, sede):
    """Una contraseña vacía es ausencia de contraseña. Si se cifrara, la
    interfaz mostraría «tiene contraseña configurada» sobre nada."""
    d = _dispositivo(sede)
    d.password = ""
    db.add(d)
    db.commit()

    assert d.password_cifrada is None
    assert d.password is None


# ── Número de serie: el ancla de la unicidad ─────────────────────────────────

def test_numero_serie_es_unico(db, sede):
    """§8.4 del diseño: la unicidad de los registros se ancla al número de
    serie del aparato y no a su identificador interno, para que borrar y
    volver a crear un dispositivo no duplique su histórico. Eso exige que la
    serie sea única. La reutilización de la fila es la Tarea 8."""
    db.add(_dispositivo(sede, numero_serie="SN-001"))
    db.commit()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(_dispositivo(sede, direccion="10.0.0.2",
                                numero_serie="SN-001"))


def test_varios_dispositivos_pueden_estar_sin_identificar(db, sede):
    """La serie se conoce cuando se habla con el aparato, no cuando se teclea
    su IP. Dos dispositivos recién dados de alta y todavía sin serie tienen
    que convivir: con NULL únicos, dar de alta el segundo fallaría."""
    db.add(_dispositivo(sede, direccion="10.0.0.1"))
    db.add(_dispositivo(sede, direccion="10.0.0.2"))
    db.commit()

    sin_serie = db.query(Dispositivo).filter(Dispositivo.numero_serie.is_(None))
    assert sin_serie.count() == 2


# ── Estado, pertenencia y valores por defecto ────────────────────────────────

def test_dispositivo_nace_activo_y_sin_verificar(db, sede):
    """`activo` existe porque el borrado de un dispositivo es lógico y nunca
    físico (Tarea 8): sus registros lo referencian. Y el estado observado
    arranca en el valor pesimista, igual que en el catálogo."""
    d = _dispositivo(sede)
    db.add(d)
    db.commit()

    assert d.activo is True
    assert d.estado_compatibilidad == "sin_verificar"


def test_dispositivo_rechaza_un_estado_de_compatibilidad_desconocido(db, sede):
    """Misma taxonomía cerrada que el catálogo, y también con CHECK en la
    base: el estado observado no puede inventar valores que la matriz pública
    de la Fase 11 no sabe mostrar."""
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(_dispositivo(sede, estado_compatibilidad="va_bien"))


def test_dispositivo_exige_pertenecer_a_una_sede(db):
    """La sede aporta la zona horaria con la que se completa el instante de
    cada marcación (§7.5). Un dispositivo huérfano no sabría en qué día cae lo
    que lee."""
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(Dispositivo(tipo="hikvision", direccion="10.0.0.1"))


def test_la_sede_conoce_sus_dispositivos(db, sede):
    """Relación en los dos sentidos: la Tarea 15 recorre los dispositivos
    activos y la 16 filtra informes por la sede del dispositivo donde cayó la
    marca."""
    db.add(_dispositivo(sede, direccion="10.0.0.1"))
    db.add(_dispositivo(sede, direccion="10.0.0.2"))
    db.commit()
    db.refresh(sede)

    assert len(sede.dispositivos) == 2
    assert sede.dispositivos[0].sede.nombre == "Principal"


def test_puerto_por_defecto_es_http(db, sede):
    """80 es lo que usa el único adaptador que existe hoy. Cada adaptador
    declarará su propio puerto habitual en la Tarea 12; esto solo evita que el
    campo nazca nulo."""
    d = _dispositivo(sede)
    db.add(d)
    db.commit()
    assert d.puerto == 80


def test_el_resultado_de_la_ultima_prueba_arranca_vacio(db, sede):
    """Un dispositivo recién dado de alta no se ha probado. Que los tres
    campos nazcan en nulo es lo que permite a la interfaz distinguir «sin
    probar» de «probado y falló», que no es lo mismo."""
    d = _dispositivo(sede)
    db.add(d)
    db.commit()

    assert d.ultima_marcacion is None
    assert d.ultima_prueba_en is None
    assert d.ultima_prueba_ok is None
    assert d.ultima_prueba_mensaje is None
