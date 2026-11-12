"""
extractor_hikvision.py
Extrae eventos de acceso del biométrico Hikvision y los guarda en la base.

QUÉ ES ESTE MÓDULO DESDE LA TAREA 11
Una FACHADA. El código que habla ISAPI —paginación, traducción de errores,
vocabulario `EVENT_MAP`/`AUTH_MINORS`, división del día cuando el aparato
trunca— se movió a `backend/adaptadores/hikvision.py`, detrás del contrato de
adaptador. Aquí quedan dos cosas:

  1. La forma de PERSISTENCIA (`normalize`, `parse_events`, `save_to_db`),
     que es lo que la suite de caracterización fija y lo que el resto del
     sistema consume hoy.
  2. La orquestación `main`, que la Tarea 15 reemplaza por una extracción
     multi-dispositivo.

No hay dos copias del código ISAPI: `fetch_range` y `fetch_day` delegan en el
adaptador.

LA CONFIGURACIÓN YA NO ESTÁ EN EL CÓDIGO
`backend/device_config.py` está borrado. Leía `DEVICE_IP`, `DEVICE_USER` y
`DEVICE_PASS` del entorno **al importar**, como constantes de módulo y con
valores por defecto incrustados: un único aparato, fijado para toda la vida
del proceso, imposible de cambiar sin reiniciar.

Ahora `main` resuelve la configuración EN TIEMPO DE EJECUCIÓN desde la fila de
`Dispositivo`, y los argumentos de línea de comandos la sobrescriben si se
pasan. La contraseña se descifra en memoria, en el momento de usarla.
"""
import socket
import argparse
from datetime import date, timedelta, datetime

import requests  # noqa: F401 - la caracterización parchea `requests.post` por aquí

# Imports de la base de datos
from backend.database import SessionLocal
from backend.models import RegistroAsistencia
from backend.timezone import hoy_bogota
from backend import config_service
from backend.dispositivo_service import dispositivos_activos

# El transporte ISAPI y el vocabulario viven en el adaptador. Se reexportan
# para no mantener dos copias y para que quien ya importaba de aquí siga
# funcionando.
from backend.adaptadores.hikvision import (  # noqa: F401
    AUTH_MINORS,
    BATCH_SIZE,
    EVENT_MAP,
    ConexionISAPI,
    DeviceUnavailableError,
    partir_dia,
    url_eventos,
)


# ── API: delegación en el adaptador ──────────────────────────────────────────
def fetch_range(start_iso, end_iso, ip=None, user=None, password=None, url=None):
    """Los eventos crudos de un rango. -> (eventos, total).

    La configuración entra por parámetro, nunca desde una constante de
    módulo. Sin `ip` no hay aparato al que preguntar: es responsabilidad del
    llamador resolverlo, y `main` lo saca de la base de datos.
    """
    con = ConexionISAPI(direccion=ip, usuario=user, password=password,
                        url_eventos_override=url)
    return con.traer_rango(start_iso, end_iso)


def fetch_day(day, ip=None, user=None, password=None, url=None):
    """Un día entero, partiéndolo si el aparato trunca la respuesta.

    La lógica de división vive en el adaptador (`partir_dia`) y recibe la
    función de rango inyectada. Se le pasa un cierre que llama a
    `fetch_range` POR SU NOMBRE DE MÓDULO a propósito: así sigue siendo el
    punto de sustitución que las pruebas usan para programar ventanas.
    """
    return partir_dia(
        day,
        lambda s, e: fetch_range(s, e, ip=ip, user=user, password=password, url=url),
    )


def normalize(e):
    major, minor = int(e.get("major", 0)), int(e.get("minor", 0))
    raw_t = e.get("time", "")
    try:
        dt = datetime.fromisoformat(raw_t)
        event_date = dt.date()
        event_time = dt.time()
    except (ValueError, TypeError, AttributeError):
        event_date = None
        event_time = None

    return {
        "Event Type":          EVENT_MAP.get((major, minor), f"Event({major},{minor})"),
        "Card Holder":         e.get("name", "")             if minor in AUTH_MINORS else "",
        "Employee ID":         e.get("employeeNoString", "") if minor in AUTH_MINORS else "",
        "Event Date":          event_date,
        "Event Time":          event_time,
        "Raw Time":            raw_t
    }


# ── Base de Datos ─────────────────────────────────────────────────────────────
def save_to_db(db, new_events, include_all=False, dispositivo_id=None):
    """
    Guarda los eventos normalizados.

    `dispositivo_id` dice de qué aparato vinieron. Es opcional mientras la
    extracción siga siendo de un solo dispositivo; la Tarea 15 lo hará
    obligatorio, y entonces la columna pasa a NOT NULL y desaparece el
    respaldo transitorio de `identidad_service`.
    """
    from sqlalchemy.exc import IntegrityError
    added = 0
    for e in new_events:
        nombre = e.get("Card Holder", "").strip()
        # Omitimos eventos sin nombre de empleado si no son deseados
        if not include_all and not nombre:
            continue

        fecha = e.get("Event Date")
        hora = e.get("Event Time")

        # Dedup por empleado_id + fecha + hora (consistente con el resto del sistema).
        # Si no hay empleado_id, se cae al fallback por nombre para no perder el registro.
        emp_id = e.get("Employee ID", "").strip()
        if emp_id:
            existe = db.query(RegistroAsistencia).filter(
                RegistroAsistencia.empleado_id == emp_id,
                RegistroAsistencia.fecha == fecha,
                RegistroAsistencia.hora == hora
            ).first()
        else:
            existe = db.query(RegistroAsistencia).filter(
                RegistroAsistencia.nombre_empleado == nombre,
                RegistroAsistencia.fecha == fecha,
                RegistroAsistencia.hora == hora
            ).first()

        if not existe:
            # SAVEPOINT por registro: si el constraint
            # uq_registro_dispositivo_empleado_fecha_hora (NULLS NOT DISTINCT)
            # rechaza esta marca, se revierte SOLO este registro y se
            # conservan las marcas validas ya insertadas en este lote. Usar
            # db.rollback() aqui revertiria la transaccion completa y
            # perderia esos registros.
            try:
                with db.begin_nested():
                    registro = RegistroAsistencia(
                        empleado_id=emp_id or None,
                        nombre_empleado=nombre,
                        fecha=fecha,
                        hora=hora,
                        tipo_evento=e.get("Event Type"),
                        evento_raw=e.get("Raw Time"),
                        dispositivo_id=dispositivo_id,
                    )
                    db.add(registro)
                    db.flush()
                added += 1
            except IntegrityError:
                print(
                    f"[DEDUP-BD] Registro duplicado ignorado "
                    f"(constraint): emp_id={emp_id!r} nombre={nombre!r} "
                    f"fecha={fecha} hora={hora}"
                )
    return added


def parse_events(raw_data, day):
    return [normalize(e) for e in raw_data]


# ── Main ──────────────────────────────────────────────────────────────────────
def _dispositivo_por_defecto(db):
    """El aparato del que extraer cuando no se indica otro.

    Mientras la extracción sea de un solo dispositivo, es el primer activo.
    La Tarea 15 recorre todos y esta función desaparece.

    Devuelve None si no hay ninguno: una instalación recién creada todavía no
    ha dado de alta su biométrico, y eso no es un fallo del extractor.
    """
    activos = dispositivos_activos(db)
    return activos[0] if activos else None


def main(start_str=None, end_str=None, progress_callback=None):
    p = argparse.ArgumentParser(description="Extractor Hikvision ISAPI -> Database")
    p.add_argument("--start",    default=hoy_bogota().strftime("%Y-%m-%d"))
    p.add_argument("--end",      default=hoy_bogota().strftime("%Y-%m-%d"))
    # Sin valores por defecto: la configuracion sale de la base de datos, y
    # estos argumentos solo existen para sobrescribirla en una ejecucion
    # puntual desde la linea de comandos.
    p.add_argument("--ip",       default=None)
    p.add_argument("--user",     default=None)
    p.add_argument("--password", default=None)
    p.add_argument("--all",      action="store_true",
                   help="Incluir eventos de sistema ademas de personas")

    # Parse args only if called from command line
    args = p.parse_args() if __name__ == "__main__" else p.parse_args([])

    start_date = start_str if start_str else args.start
    end_date = end_str if end_str else args.end

    start = date.fromisoformat(start_date)
    end   = date.fromisoformat(end_date)

    total_eventos = 0
    current = start

    db = SessionLocal()
    try:
        # La configuracion se resuelve AQUI, en tiempo de ejecucion, desde la
        # fila del dispositivo. Los argumentos la sobrescriben si se pasaron.
        dispositivo = _dispositivo_por_defecto(db)
        _ip     = args.ip or (dispositivo.direccion if dispositivo else None)
        _user   = args.user or (dispositivo.usuario if dispositivo else None)
        # La contrasena se descifra en memoria y en el momento de usarla.
        _pass   = args.password or (dispositivo.password if dispositivo else None)
        _puerto = (dispositivo.puerto or 80) if dispositivo else 80
        _disp_id = dispositivo.id if dispositivo else None
        _url    = url_eventos(_ip, _puerto)

        msg_init = (f"Modo       : GUARDAR EN BASE DE DATOS\n"
                    f"Desde      : {start}\nHasta      : {end}")
        print(f"{'='*50}\n{msg_init}\n{'='*50}")

        if progress_callback:
            progress_callback(
                f"Conectando al dispositivo para extraer desde {start} hasta {end}...")

        # Check rápido de conectividad: socket connect al puerto del aparato
        # con timeout corto. Si falla, abortamos antes de gastar timeouts de
        # 15s por cada sub-consulta. ICMP puede estar bloqueado por firewall
        # del dispositivo, por eso TCP es más confiable.
        try:
            with socket.create_connection((_ip, _puerto), timeout=3):
                pass
        except (socket.timeout, ConnectionRefusedError, OSError) as e:
            msg = f"[ERROR] Biométrico no responde, abortando extracción ({e})"
            print(msg)
            if progress_callback:
                progress_callback(msg)
            raise DeviceUnavailableError(
                f"Biométrico {_ip}:{_puerto} no responde: {e}") from e

        while current <= end:
            msg_day = f"Procesando {current}..."
            print(f"\n{msg_day}")
            if progress_callback:
                progress_callback(msg_day)

            try:
                raw, total_esperado = fetch_day(
                    current, ip=_ip, user=_user, password=_pass, url=_url
                )
            except DeviceUnavailableError as e:
                # Falla de red real: el día actual NO se pudo obtener.
                # Hacemos rollback de lo que estuviera pendiente y detenemos
                # el avance. Los días anteriores ya fueron commiteados y se
                # conservan; el llamador (main.py) NO debe actualizar
                # ultima_extraccion a algo posterior al último día exitoso.
                msg = f"  [ERROR] {current}: {e} -> deteniendo bucle"
                print(msg)
                if progress_callback:
                    progress_callback(msg)
                db.rollback()
                raise

            evts  = parse_events(raw, current)
            guardados = save_to_db(db, evts, include_all=args.all,
                                   dispositivo_id=_disp_id)

            total_eventos += guardados
            msg_res = f"  -> {guardados} nuevos registros guardados."
            print(msg_res)
            if progress_callback:
                progress_callback(msg_day + msg_res)

            # Auto-verificación: si el total reportado por el dispositivo
            # es mayor que lo que pudimos descargar (incluso con fallback),
            # persistir una alerta para que el dashboard la muestre.
            if len(raw) < total_esperado:
                config_service.add_alerta_extraccion(
                    db, current, total_esperado, len(raw)
                )
                print(f"  [ALERTA] {current}: esperado={total_esperado}, "
                      f"obtenido={len(raw)} -> alerta guardada")
            else:
                # Si había una alerta previa y ahora se completó, limpiarla
                config_service.clear_alerta_extraccion(db, current)

            # Commit por día: si falla un día posterior, los anteriores ya
            # están persistidos. El dedup permite reintentar el rango
            # completo sin duplicados.
            db.commit()

            current += timedelta(days=1)

    except DeviceUnavailableError:
        # El rollback/cierre ya se manejó donde ocurrió la excepción.
        raise
    except Exception as e:
        print(f"Error procesando {current}: {e}")
        db.rollback()
        raise e
    finally:
        try:
            db.close()
        except Exception:
            pass

    msg_fin = f"Extracción completada. {total_eventos} nuevos registros."
    print(f"\n{'='*50}\n{msg_fin}\n{'='*50}")
    if progress_callback:
        progress_callback(msg_fin)


if __name__ == "__main__":
    main()
