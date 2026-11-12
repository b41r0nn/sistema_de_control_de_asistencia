"""
sync_empleados.py
Sincroniza la tabla Empleado, y sus credenciales, con las personas enroladas
en el biométrico.

DESDE LA TAREA 11 NO HABLA ISAPI
La consulta al aparato se hace por el contrato de adaptador
(`listar_empleados`), no con `requests` a una URL construida aquí. Este
módulo era el SEGUNDO consumidor de ISAPI del sistema, y mientras lo fuera
habría dos sitios que mantener cuando cambiara el protocolo.

Nunca elimina empleados ni credenciales; solo crea o actualiza nombres.
"""
from typing import Callable, List, Optional

from sqlalchemy.orm import Session

from .adaptadores import crear
from .dispositivo_service import dispositivos_activos
from .models import Dispositivo, Empleado, EmpleadoCredencial


def listar_enrolados(
    dispositivo,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> List[dict]:
    """Las personas enroladas en ese aparato, vía su adaptador.

    Devuelve dicts con `codigo` y `nombre`, que es la forma que fija el
    contrato: este módulo ya no sabe que Hikvision los llama `employeeNo` y
    `name`.
    """
    adaptador = crear(dispositivo)
    if not adaptador.capacidades().listar_empleados:
        raise ValueError(
            f"El dispositivo {dispositivo.id} es de tipo "
            f"{dispositivo.tipo!r}, que no se puede consultar. En un aparato "
            f"de solo empuje los empleados se dan de alta por reconciliación, "
            f"no por descarga."
        )
    if progress_callback:
        progress_callback("Descargando empleados del dispositivo...")
    return adaptador.listar_empleados()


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

    users = listar_enrolados(dispositivo, progress_callback)
    creados = 0
    actualizados = 0
    credenciales_creadas = 0

    for u in users:
        emp_no = str(u.get("codigo", "")).strip()
        nombre = str(u.get("nombre", "")).strip()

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
