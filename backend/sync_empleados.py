"""
sync_empleados.py
Sincroniza la tabla Empleado con las personas enroladas en el biométrico
Hikvision vía ISAPI /ISAPI/AccessControl/UserInfo/Search.
Nunca elimina empleados existentes; solo crea o actualiza nombres.
"""
from datetime import datetime
from typing import Callable, List, Optional

import requests
from requests.auth import HTTPDigestAuth
from sqlalchemy.orm import Session

from .dispositivo_service import dispositivos_activos
from .models import Dispositivo, Empleado, EmpleadoCredencial
from .device_lock import device_lock
from .device_config import (
    DEVICE_IP as IP,
    DEVICE_USER as USER,
    DEVICE_PASS as PASS,
    USER_INFO_URL as URL,
)

BATCH_SIZE = 1000


def _fetch_user_info_page(
    session: requests.Session,
    position: int,
    max_results: int,
) -> tuple:
    """Consulta una página del endpoint UserInfo."""
    payload = {
        "UserInfoSearchCond": {
            "searchID": "1",
            "searchResultPosition": position,
            "maxResults": max_results,
        }
    }
    try:
        with device_lock:
            r = session.post(
                URL,
                json=payload,
                auth=HTTPDigestAuth(USER, PASS),
                timeout=15,
            )
        r.raise_for_status()
        data = r.json()
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"Error consultando {URL}: {e}")

    search = data.get("UserInfoSearch", {})
    users  = search.get("UserInfo", []) or []
    total  = int(search.get("totalMatches", 0) or 0)
    num    = int(search.get("numOfMatches", len(users)) or len(users))
    return users, total, num


def fetch_all_user_info(
    progress_callback: Optional[Callable[[str], None]] = None,
) -> List[dict]:
    """Descarga todas las personas enroladas en el dispositivo."""
    session = requests.Session()
    all_users: List[dict] = []
    position = 0
    total = None

    while True:
        users, total_reported, _ = _fetch_user_info_page(
            session, position, BATCH_SIZE
        )
        if total is None:
            total = total_reported

        all_users.extend(users)

        if progress_callback:
            progress_callback(
                f"Descargando empleados del dispositivo: {len(all_users)}/{total}"
            )

        if not users:
            break
        position += len(users)

    return all_users


def _dispositivo_de_sincronizacion(db, dispositivo_id):
    """El aparato contra el que se sincroniza.

    Si no se indica, se usa el único activo. Con cero o con varios se falla
    en voz alta en vez de elegir: colgar las credenciales del aparato
    equivocado las haría irresolubles, y la persona desaparecería de los
    informes sin que nada fallara. La Tarea 12 pasará el dispositivo
    explícitamente desde la interfaz.
    """
    if dispositivo_id is not None:
        d = db.get(Dispositivo, dispositivo_id)
        if d is None:
            raise ValueError(f"No existe el dispositivo {dispositivo_id}")
        return d

    activos = dispositivos_activos(db)
    if len(activos) == 1:
        return activos[0]
    if not activos:
        raise ValueError(
            "No hay ningún dispositivo activo contra el que sincronizar. "
            "Dá de alta el biométrico en Administración primero."
        )
    raise ValueError(
        "Hay varios dispositivos activos: indicá contra cuál sincronizar. "
        "Las credenciales pertenecen a un aparato concreto."
    )


def sync_empleados(
    db: Session,
    dispositivo_id: Optional[int] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> dict:
    """
    Sincroniza empleados desde el biométrico y les crea su CREDENCIAL.

    Desde la Fase 1b del plan 2026-11-10-plataforma-multibiometrico, el código
    del aparato ya no es un atributo de la persona: es una credencial válida
    solo dentro de ese aparato (§8.2). Así que sincronizar no es solo crear
    empleados, es crear la credencial que liga a cada persona con el equipo
    donde se enroló.

    Reglas, en este orden:
    - Si ya existe la credencial (dispositivo, código), se actualiza el nombre
      del empleado al que apunta.
    - Si no existe pero hay un `Empleado` con ese `employee_id`, se le cuelga
      la credencial a ÉL. Es el camino que evita duplicar personas que ya
      estaban dadas de alta antes de esta fase.
    - Si no existe ninguno, se crea el empleado y su credencial.
    - NUNCA elimina empleados ni credenciales.
    """
    dispositivo = _dispositivo_de_sincronizacion(db, dispositivo_id)

    users = fetch_all_user_info(progress_callback)
    creados = 0
    actualizados = 0
    credenciales_creadas = 0

    for u in users:
        emp_no = str(u.get("employeeNo", "")).strip()
        nombre = str(u.get("name", "")).strip()

        if not emp_no or not nombre:
            continue

        cred = (
            db.query(EmpleadoCredencial)
            .filter(EmpleadoCredencial.dispositivo_id == dispositivo.id,
                    EmpleadoCredencial.codigo_en_equipo == emp_no)
            .first()
        )

        if cred is not None:
            if cred.empleado.nombre != nombre:
                cred.empleado.nombre = nombre
                actualizados += 1
            continue

        # Sin credencial todavía. Antes de crear una persona, buscar si ya
        # existe: duplicarla partiría su histórico en dos.
        empleado = (
            db.query(Empleado)
            .filter(Empleado.employee_id == emp_no)
            .first()
        )
        if empleado is None:
            empleado = Empleado(
                employee_id=emp_no,
                nombre=nombre,
                departamento=None,
                turno_id=None,
                activo=True,
            )
            db.add(empleado)
            db.flush()
            creados += 1
        elif empleado.nombre != nombre:
            empleado.nombre = nombre
            actualizados += 1

        db.add(EmpleadoCredencial(
            empleado_id=empleado.id,
            dispositivo_id=dispositivo.id,
            codigo_en_equipo=emp_no,
        ))
        credenciales_creadas += 1

    db.commit()
    return {
        "total_en_dispositivo": len(users),
        "creados": creados,
        "actualizados": actualizados,
        "credenciales_creadas": credenciales_creadas,
        "dispositivo_id": dispositivo.id,
    }
