"""
tests/test_adaptadores.py
El contrato de adaptador. Tarea 10 del plan
2026-11-10-plataforma-multibiometrico, que abre la Fase 2.

POR QUÉ ESTE ARCHIVO IMPORTA MÁS QUE SU TAMAÑO
El diseño (§7.1) dice que si el contrato no es serializable desde el primer
día, el agente local del Hito 3 obliga a rehacer las fases 2, 3, 4, 6 y 8. El
contrato no es una clase abstracta que se llama en proceso: es algo que tiene
que poder VIAJAR por la red hasta un agente instalado en la red del cliente, y
ejecutar allí el mismo código sin reescribirlo.

Las tres propiedades que el diseño declara no negociables, y que se fijan
aquí:
  1. Serializable y remota: entradas, salidas, errores y diagnóstico son
     datos primitivos, toda operación es idempotente y tiene plazo máximo.
  2. Capacidades declaradas: cada adaptador dice qué sabe hacer, y lo que no
     declara no se puede invocar.
  3. Taxonomía canónica cerrada, con el código del fabricante al lado.
"""
from datetime import datetime, timedelta, timezone

import pytest

from backend.adaptadores import (
    AdaptadorBase,
    Capacidades,
    CapacidadNoSoportada,
    Descarte,
    Marcacion,
    ResultadoMarcaciones,
    ResultadoPrueba,
    TipoMarcacion,
    TipoDesconocido,
    obtener,
    registrar,
    tipos_registrados,
)

BOGOTA = timezone(timedelta(hours=-5))


def _marcacion(**kw):
    datos = dict(
        codigo_en_equipo="1001",
        instante=datetime(2026, 10, 13, 7, 52, 10, tzinfo=BOGOTA),
        tipo=TipoMarcacion.AUTENTICACION_VALIDA,
        crudo="5/38",
    )
    datos.update(kw)
    return Marcacion(**datos)


# ── La taxonomía ─────────────────────────────────────────────────────────────

def test_la_taxonomia_de_marcacion_es_exactamente_esta():
    """Taxonomía CERRADA. El núcleo decide con `tipo` y nunca mira `crudo`
    (§7.4); si un adaptador pudiera inventar un cuarto valor, el núcleo
    acabaría con condicionales por marca, que es el anti-objetivo declarado:
    «que añadir una marca obligue a tocar el núcleo»."""
    assert {t.value for t in TipoMarcacion} == {
        "autenticacion_valida", "autenticacion_fallida", "evento_sistema"}


def test_tipo_de_marcacion_no_admite_valores_fuera_de_la_taxonomia():
    with pytest.raises(ValueError):
        TipoMarcacion("compatible")
    with pytest.raises(ValueError):
        Marcacion.desde_dict({
            "codigo_en_equipo": "1001",
            "instante": "2026-10-13T07:52:10-05:00",
            "tipo": "entrada",            # no existe
            "crudo": "5/38",
        })


def test_solo_la_autenticacion_valida_cuenta_para_el_calculo():
    """Regla del diseño expresada en el propio contrato, para que ningún
    adaptador tenga que recordarla: el resto se guarda para diagnóstico y no
    se cuenta."""
    assert _marcacion(tipo=TipoMarcacion.AUTENTICACION_VALIDA).cuenta_para_asistencia
    assert not _marcacion(tipo=TipoMarcacion.AUTENTICACION_FALLIDA).cuenta_para_asistencia
    assert not _marcacion(tipo=TipoMarcacion.EVENTO_SISTEMA).cuenta_para_asistencia


# ── Serializable sin pérdida ─────────────────────────────────────────────────

def test_marcacion_viaja_serializada_sin_perdida():
    """La prueba que el plan pide por nombre, y la razón de ser de la fase:
    «el contrato del adaptador se serializa y se deserializa sin pérdida,
    aunque todavía no viaje a ningún sitio»."""
    m = _marcacion(nombre_reportado="Pérez, Ana")
    assert Marcacion.desde_dict(m.a_dict()) == m


def test_marcacion_sin_nombre_reportado_viaja_igual():
    """El `ATTLOG` de ZKTeco no informa nombre: `nombre_reportado` queda en
    nulo y la marcación tiene que cruzar la red igual (§7.4.2)."""
    m = _marcacion()
    assert m.nombre_reportado is None
    assert Marcacion.desde_dict(m.a_dict()) == m


def test_lo_serializado_son_primitivos_que_aguantan_JSON():
    """No basta con que el ida y vuelta funcione en memoria: tiene que poder
    cruzar HTTP. Si algún campo fuera un objeto de Python, el agente del Hito
    3 no podría recibirlo sin un formato propio."""
    import json

    m = _marcacion(nombre_reportado="Pérez, Ana")
    texto = json.dumps(m.a_dict())
    assert Marcacion.desde_dict(json.loads(texto)) == m


def test_el_instante_conserva_su_desfase_al_viajar():
    """Un instante que pierde la zona al serializarse mete marcas en el día
    equivocado al otro lado de la red, y nada falla."""
    m = _marcacion(instante=datetime(2026, 10, 13, 7, 52, 10, tzinfo=BOGOTA))
    assert m.a_dict()["instante"].endswith("-05:00")
    vuelta = Marcacion.desde_dict(m.a_dict())
    assert vuelta.instante.utcoffset() == timedelta(hours=-5)


def test_el_crudo_sobrevive_al_viaje():
    """El código original del fabricante se conserva para diagnóstico, como
    ya hace hoy `evento_raw`. El núcleo no lo mira, pero quien depura sí."""
    m = _marcacion(crudo="major=5 minor=104")
    assert Marcacion.desde_dict(m.a_dict()).crudo == "major=5 minor=104"


# ── El instante es obligatorio y con zona ────────────────────────────────────

def test_instante_sin_zona_es_rechazado_por_el_contrato():
    """§7.5: el adaptador entrega un instante CON zona. Si el aparato no la
    reporta, el adaptador la completa con la de la sede. Un instante ingenuo
    es un error de programación del adaptador, no un dato: se rechaza al
    construir, no más tarde, cuando ya no se sabe de dónde vino."""
    with pytest.raises(ValueError, match="zona"):
        _marcacion(instante=datetime(2026, 10, 13, 7, 52, 10))


def test_instante_tiene_que_ser_un_datetime():
    with pytest.raises(TypeError):
        _marcacion(instante="2026-10-13T07:52:10-05:00")


def test_marcacion_exige_codigo():
    """Sin código no hay a quién atribuir la marca: no es una marcación, es
    un descarte."""
    with pytest.raises(ValueError):
        _marcacion(codigo_en_equipo="")


# ── Descartes: lo que no se pudo convertir ───────────────────────────────────

def test_evento_con_hora_ilegible_produce_descarte_con_motivo_no_marcacion():
    """§7.4.1, el primero de los dos choques resueltos antes de esta fase.

    `instante` es obligatorio y con zona, así que un evento cuya hora el
    aparato informa ilegible NO puede cruzar el contrato. No se inventa una
    hora ni se devuelve una marcación a medias: va a `descartes` con el
    motivo, y se informa. Nada se descarta en silencio; lo que cambia
    respecto a hoy es que deja de fingirse que se guardó."""
    d = Descarte(crudo="2026-13-45T99:00:00", motivo="marca de tiempo ilegible")

    assert Descarte.desde_dict(d.a_dict()) == d
    assert d.motivo


def test_un_descarte_exige_motivo():
    """Un descarte sin motivo es una pérdida silenciosa con otro nombre:
    aparecería en un contador y nadie sabría qué arreglar."""
    with pytest.raises(ValueError):
        Descarte(crudo="algo", motivo="")


def test_el_resultado_lleva_marcaciones_y_descartes_juntos():
    """Van juntos a propósito: quien recibe el lote tiene que ver en el mismo
    sitio lo que entró y lo que no. Devolver solo las marcaciones haría
    invisible el descarte."""
    r = ResultadoMarcaciones(
        marcaciones=[_marcacion()],
        descartes=[Descarte(crudo="x", motivo="marca de tiempo ilegible")],
    )
    assert ResultadoMarcaciones.desde_dict(r.a_dict()) == r


def test_un_resultado_vacio_es_valido_y_no_es_un_error():
    """Un domingo sin marcaciones no es un fallo del aparato. Confundirlo con
    uno es justo lo que `DeviceUnavailableError` existe para evitar."""
    r = ResultadoMarcaciones()
    assert r.marcaciones == []
    assert r.descartes == []
    assert ResultadoMarcaciones.desde_dict(r.a_dict()) == r


# ── Capacidades declaradas ───────────────────────────────────────────────────

class AdaptadorDeTirar(AdaptadorBase):
    """Como Hikvision: se le pregunta y responde."""
    TIPO = "prueba_pull"
    CAPACIDADES = Capacidades(probar_conexion=True, listar_empleados=True,
                              traer_marcaciones=True, recibir_empuje=False)

    def _probar_conexion(self):
        return ResultadoPrueba(ok=True, mensaje="todo bien")

    def _listar_empleados(self):
        return [{"codigo": "1001", "nombre": "Pérez, Ana"}]

    def _traer_marcaciones(self, desde, hasta):
        return ResultadoMarcaciones(marcaciones=[_marcacion()])


class AdaptadorDeEmpujar(AdaptadorBase):
    """Como ZKTeco por ADMS: manda lo que quiere cuando quiere, y no se le
    puede preguntar nada."""
    TIPO = "prueba_push"
    CAPACIDADES = Capacidades(probar_conexion=False, listar_empleados=False,
                              traer_marcaciones=False, recibir_empuje=True)

    def _recibir_empuje(self, carga):
        return ResultadoMarcaciones(marcaciones=[_marcacion()])


def test_adaptador_de_empuje_declara_que_no_sabe_listar_empleados():
    """§7.1: un ZKTeco por empuje no se puede consultar, así que no puede
    listar empleados ni probar conexión bajo demanda. La interfaz de
    Administración dibuja solo lo que aplica (Tarea 14), y en un aparato de
    solo empuje los empleados se dan de alta por reconciliación (§8.3)."""
    caps = AdaptadorDeEmpujar(dispositivo=None).capacidades()

    assert caps.recibir_empuje is True
    assert caps.listar_empleados is False
    assert caps.probar_conexion is False
    assert caps.traer_marcaciones is False


def test_lo_que_no_se_declara_no_se_puede_invocar():
    """Las capacidades no son una pista para la interfaz: son el contrato.

    Si solo sirvieran para ocultar un botón, cualquier código podría llamar
    igual al método y recibir basura o una excepción de red confusa. Falla en
    voz alta y nombra la capacidad que falta."""
    push = AdaptadorDeEmpujar(dispositivo=None)

    with pytest.raises(CapacidadNoSoportada, match="listar_empleados"):
        push.listar_empleados()
    with pytest.raises(CapacidadNoSoportada, match="probar_conexion"):
        push.probar_conexion()
    with pytest.raises(CapacidadNoSoportada, match="traer_marcaciones"):
        push.traer_marcaciones(None, None)


def test_un_adaptador_que_declara_una_capacidad_tiene_que_implementarla():
    """Declarar sin implementar sería lo peor de los dos mundos: la interfaz
    dibuja el botón y el usuario recibe un error al pulsarlo. Se detecta al
    definir la clase, no en producción."""
    with pytest.raises(TypeError, match="traer_marcaciones"):
        class AdaptadorMentiroso(AdaptadorBase):
            TIPO = "prueba_mentiroso"
            CAPACIDADES = Capacidades(traer_marcaciones=True)
            # falta `_traer_marcaciones`


def test_las_capacidades_viajan_serializadas():
    """La interfaz de Administración las consume por la API (Tarea 12), y el
    agente del Hito 3 por la red."""
    caps = Capacidades(probar_conexion=True, listar_empleados=False,
                       traer_marcaciones=True, recibir_empuje=False)
    assert Capacidades.desde_dict(caps.a_dict()) == caps


def test_por_defecto_un_adaptador_no_sabe_hacer_nada():
    """El valor seguro es el pesimista, igual que en el catálogo: un
    adaptador nuevo que olvide declarar sus capacidades no finge saber hacer
    cosas que no ha implementado."""
    caps = Capacidades()
    assert not any([caps.probar_conexion, caps.listar_empleados,
                    caps.traer_marcaciones, caps.recibir_empuje])


# ── Resultado de la prueba de conexión ───────────────────────────────────────

def test_el_resultado_de_prueba_viaja_serializado():
    r = ResultadoPrueba(ok=False, mensaje="HTTP 401 desde 10.0.0.1",
                        detalles={"firmware": "V2.3.8", "latencia_ms": 42})
    assert ResultadoPrueba.desde_dict(r.a_dict()) == r


def test_el_resultado_de_prueba_exige_mensaje():
    """Un fallo sin mensaje no se puede diagnosticar, y el informe de
    diagnóstico de la Tarea 13 se construye con esto."""
    with pytest.raises(ValueError):
        ResultadoPrueba(ok=False, mensaje="")


# ── Plazo máximo ─────────────────────────────────────────────────────────────

def test_toda_operacion_tiene_plazo_maximo():
    """§7.1: «toda operación es idempotente y tiene plazo máximo».

    Sin plazo, un aparato que acepta la conexión y no responde deja colgada
    la extracción del lote entero, y con N dispositivos eso es un cuelgue
    silencioso en vez de un fallo que se reporta (Tarea 15)."""
    a = AdaptadorDeTirar(dispositivo=None)
    assert a.plazo_segundos > 0


def test_el_plazo_se_puede_ajustar_por_dispositivo():
    """Un aparato al otro lado de un enlace lento necesita más margen que uno
    en la misma red, y eso es configuración del dispositivo, no del código."""
    a = AdaptadorDeTirar(dispositivo=None, plazo_segundos=45)
    assert a.plazo_segundos == 45


# ── El registro por tipo ─────────────────────────────────────────────────────

def test_registrar_y_obtener_un_adaptador_por_su_tipo():
    """El registro es lo que permite que el núcleo no sepa de marcas: recibe
    un `Dispositivo.tipo` y obtiene la clase que sabe hablar con él."""
    registrar("prueba_pull", AdaptadorDeTirar)
    assert obtener("prueba_pull") is AdaptadorDeTirar
    assert "prueba_pull" in tipos_registrados()


def test_obtener_un_tipo_desconocido_falla_en_voz_alta():
    """Un dispositivo con un tipo que ningún adaptador atiende es un error de
    configuración. Devolver None haría que el fallo apareciera más tarde y
    más lejos."""
    with pytest.raises(TipoDesconocido, match="marca_inexistente"):
        obtener("marca_inexistente")


def test_registrar_dos_veces_la_misma_clase_es_inocuo():
    """Los módulos se importan más de una vez en una suite y en un
    `reload`."""
    registrar("prueba_pull", AdaptadorDeTirar)
    registrar("prueba_pull", AdaptadorDeTirar)
    assert obtener("prueba_pull") is AdaptadorDeTirar


def test_registrar_otra_clase_bajo_un_tipo_ya_tomado_falla():
    """Pisar un adaptador en silencio significaría extraer con el equivocado:
    las marcas entrarían mal traducidas y nadie sabría por qué."""
    registrar("prueba_pull", AdaptadorDeTirar)
    with pytest.raises(ValueError, match="prueba_pull"):
        registrar("prueba_pull", AdaptadorDeEmpujar)


def test_el_registro_exige_que_la_clase_cumpla_el_contrato():
    with pytest.raises(TypeError):
        registrar("cualquier_cosa", dict)


# ── El contrato de punta a punta ─────────────────────────────────────────────

def test_un_adaptador_de_tirar_entrega_el_resultado_del_contrato():
    """El núcleo consume SIEMPRE esta forma, venga de la marca que venga."""
    a = AdaptadorDeTirar(dispositivo=None)

    assert a.probar_conexion().ok is True
    assert a.listar_empleados() == [{"codigo": "1001", "nombre": "Pérez, Ana"}]
    r = a.traer_marcaciones(None, None)
    assert isinstance(r, ResultadoMarcaciones)
    assert r.marcaciones[0].tipo is TipoMarcacion.AUTENTICACION_VALIDA


def test_el_resultado_de_traer_marcaciones_cruza_la_red_completo():
    """La prueba que de verdad protege el Hito 3: lo que un adaptador
    devuelve, serializado y reconstruido al otro lado, es lo mismo. Si esto
    fallara en la Fase 7 habría que rehacer las fases 2, 3, 4, 6 y 8."""
    a = AdaptadorDeTirar(dispositivo=None)
    r = a.traer_marcaciones(None, None)

    assert ResultadoMarcaciones.desde_dict(r.a_dict()) == r
