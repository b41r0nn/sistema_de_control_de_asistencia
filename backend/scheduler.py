from apscheduler.schedulers.background import BackgroundScheduler
from backend import extraccion_service
from .database import SessionLocal
from .sync_empleados import sync_empleados
from .email_service import enviar_reporte_semanal, enviar_reporte_mensual
from .config_service import get_periodicidad, set_ultima_extraccion
from .extraction_lock import acquire_extraction_lock, release_extraction_lock

scheduler = BackgroundScheduler()


def tarea_extraccion_periodica():
    """Extrae eventos del día actual cada hora en horario laboral (6-20)."""
    print("[SCHEDULER] Ejecutando extracción periódica programada...")
    if not acquire_extraction_lock(blocking=False):
        print("[SCHEDULER] Extracción omitida: ya hay una extracción en curso.")
        return
    try:
        print("[EXTRACCION] Disparador: scheduler (cron hour=6-20, minute=0)")
        from backend.timezone import hoy_bogota
        hoy = hoy_bogota().isoformat()
        extraccion_service.extraer_rango(hoy, hoy)
        # Solo si la extracción fue exitosa (sin dispositivos fallidos),
        # registramos el timestamp. extraer_rango levanta
        # DeviceUnavailableError si alguno falló, y no llegamos aquí.
        db = SessionLocal()
        try:
            set_ultima_extraccion(db)
        finally:
            db.close()
        print("[SCHEDULER] Extracción periódica completada y registrada.")
    except Exception as e:
        print(f"[SCHEDULER ERROR] Extracción diaria: {e}")
    finally:
        release_extraction_lock()


def tarea_sync_empleados_diaria():
    """Sincroniza empleados enrolados en el biométrico a las 7:00 AM."""
    print("[SCHEDULER] Sincronizando empleados desde el biométrico...")
    db = SessionLocal()
    try:
        result = sync_empleados(db)
        print(f"[SCHEDULER] Empleados sincronizados: {result}")
    except Exception as e:
        print(f"[SCHEDULER ERROR] Sincronización empleados: {e}")
    finally:
        db.close()


def tarea_reporte_semanal():
    """Genera y envía el reporte semanal según la configuración."""
    print("[SCHEDULER] Generando y enviando reporte semanal...")
    enviar_reporte_semanal()


def tarea_reporte_mensual():
    """Genera y envía el reporte mensual según la configuración."""
    print("[SCHEDULER] Generando y enviando reporte mensual...")
    enviar_reporte_mensual()


def schedule_reporte_semanal():
    """Lee la periodicidad de la BD y programa el job semanal."""
    db = SessionLocal()
    try:
        cfg = get_periodicidad(db)["semanal"]
    finally:
        db.close()

    scheduler.add_job(
        tarea_reporte_semanal,
        "cron",
        day_of_week=str(cfg["dia"]),
        hour=cfg["hora"],
        minute=cfg["minuto"],
        id="reporte_semanal",
        misfire_grace_time=60,
        coalesce=True,
        replace_existing=True,
    )


def schedule_reporte_mensual():
    """Lee la periodicidad de la BD y programa el job mensual."""
    db = SessionLocal()
    try:
        cfg = get_periodicidad(db)["mensual"]
    finally:
        db.close()

    scheduler.add_job(
        tarea_reporte_mensual,
        "cron",
        day=cfg["dia"],
        hour=cfg["hora"],
        minute=cfg["minuto"],
        id="reporte_mensual",
        misfire_grace_time=60,
        coalesce=True,
        replace_existing=True,
    )


def reschedule_report_jobs():
    """Reprograma en caliente los jobs de reportes semanal/mensual."""
    schedule_reporte_semanal()
    schedule_reporte_mensual()
    print("[SCHEDULER] Jobs de reportes reprogramados.")


def start_scheduler():
    # Configuración común a todos los jobs:
    # - misfire_grace_time=60: si el contenedor estuvo caído a la hora
    #   programada, el run "missed" SOLO se ejecuta al rearrancar si el
    #   retraso es menor o igual a 60 segundos. Si el retraso supera los
    #   60s, APScheduler descarta ese run y espera la próxima ocurrencia.
    #   Esto evita la "extracción misteriosa" al levantar el backend
    #   horas después de la hora del job.
    # - coalesce=True: si acumuló varios runs missed, los colapsa en uno
    #   solo (relevante principalmente durante el grace time).
    common = dict(misfire_grace_time=60, coalesce=True, replace_existing=True)

    # Sincronización de empleados a las 7:00 AM (antes del reporte semanal)
    scheduler.add_job(tarea_sync_empleados_diaria, "cron", hour=7, minute=0,
                      id="sync_empleados_diaria", **common)
    # Extracción periódica en horario laboral: 6 AM a 8 PM, cada hora en punto.
    # Reemplaza el job anterior de extracción diaria a las 8 PM.
    scheduler.add_job(tarea_extraccion_periodica, "cron", hour="6-20", minute=0,
                      id="extraccion_periodica", **common)
    # Reportes: leen periodicidad de la BD
    schedule_reporte_semanal()
    schedule_reporte_mensual()
    if not scheduler.running:
        scheduler.start()
    print("[SCHEDULER] Scheduler iniciado. Jobs: sync_empleados_diaria, extraccion_periodica, reporte_semanal, reporte_mensual.")
