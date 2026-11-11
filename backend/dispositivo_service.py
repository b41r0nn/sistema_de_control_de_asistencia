"""
backend/dispositivo_service.py
Alta, edición y baja de dispositivos.

Tarea 8 del plan 2026-11-10-plataforma-multibiometrico. La API y la prueba de
conexión se añaden encima en las Tareas 12 y 13.

EL PROBLEMA QUE RESUELVE ESTE MÓDULO
La unicidad de los registros se ancla al NÚMERO DE SERIE del aparato y no a su
identificador interno (§8.4). Pero una restricción de unicidad no puede
abarcar dos tablas, y la serie vive en `dispositivos`, no en cada registro.

El anclaje se consigue de otra forma: haciendo que `dispositivo_id` sea
ESTABLE para un aparato dado. Si un administrador borra un dispositivo y lo
vuelve a crear, la fila tiene que ser la misma; si fuera nueva, la siguiente
extracción volvería a bajar todo su histórico con otro `dispositivo_id` y la
restricción no lo reconocería como duplicado. El resultado serían marcas
dobles en los informes y en la nómina.

De ahí las dos reglas:
  1. Dar de alta un dispositivo cuya serie ya existe REUTILIZA la fila.
  2. El borrado es LÓGICO (`activo = False`), nunca físico: los registros de
     asistencia referencian el dispositivo.
"""
from .models import Dispositivo


def registrar_dispositivo(db, sede_id, tipo, direccion, puerto=80,
                          usuario=None, password=None, numero_serie=None,
                          nombre=None):
    """Da de alta un dispositivo, o reutiliza el que ya tenga esa serie.

    Si `numero_serie` coincide con una fila existente —incluso una dada de
    baja— se actualiza esa fila y se la reactiva, en vez de crear otra. Es lo
    que mantiene estable `dispositivo_id` y, con él, la unicidad del
    histórico.

    Sin `numero_serie` no hay nada que reutilizar: la serie se conoce al
    hablar con el aparato, no al teclear su IP, así que un alta sin serie
    siempre crea una fila nueva. En cuanto la prueba de conexión averigüe la
    serie, un alta posterior con esa serie sí reutilizará.

    Devuelve `(dispositivo, reutilizado)`.
    """
    existente = None
    if numero_serie:
        existente = (
            db.query(Dispositivo)
            .filter(Dispositivo.numero_serie == numero_serie)
            .first()
        )

    if existente is not None:
        existente.sede_id = sede_id
        existente.tipo = tipo
        existente.direccion = direccion
        existente.puerto = puerto
        existente.usuario = usuario
        if password is not None:
            existente.password = password
        if nombre is not None:
            existente.nombre = nombre
        # Volver a darlo de alta es, explícitamente, volver a activarlo.
        existente.activo = True
        db.commit()
        return existente, True

    d = Dispositivo(
        sede_id=sede_id, tipo=tipo, nombre=nombre, direccion=direccion,
        puerto=puerto, usuario=usuario, numero_serie=numero_serie,
    )
    if password is not None:
        d.password = password
    db.add(d)
    db.commit()
    return d, False


def desactivar_dispositivo(db, dispositivo_id):
    """Da de baja un dispositivo SIN borrarlo.

    Nunca se borra físicamente: `registros_asistencia.dispositivo_id` lo
    referencia, y borrar la fila dejaría el histórico huérfano o haría fallar
    la clave ajena. Un dispositivo inactivo no se consulta en la extracción
    (Tarea 15) pero su histórico sigue completo y atribuido.

    Devuelve el dispositivo, o None si no existe.
    """
    d = db.get(Dispositivo, dispositivo_id)
    if d is None:
        return None
    d.activo = False
    db.commit()
    return d


def dispositivos_activos(db):
    """Los dispositivos que la extracción debe recorrer (Tarea 15)."""
    return (
        db.query(Dispositivo)
        .filter(Dispositivo.activo == True)   # noqa: E712 - SQLAlchemy
        .order_by(Dispositivo.id)
        .all()
    )
