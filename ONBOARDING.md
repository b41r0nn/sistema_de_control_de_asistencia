# Onboarding · Sistema de Control de Asistencia Biométrica (plataforma multi-biométrico)

> Generado el 2026-12-04 a partir del README, la documentación y el código. Fuente de verdad: el código.

## 1. Resumen

**Qué es.** Sistema de control de asistencia de REDIHOS (Representaciones y Distribuciones Hospitalarias S.A.S.). Extrae marcaciones de biométricos, las guarda en PostgreSQL, expone una API REST (FastAPI) y un panel web (Nginx + HTML/JS) para dashboard, tardanzas, informes Excel, correo automático y administración de empleados, turnos, roles, sedes y dispositivos.

**Para quién.** Usuarios internos de REDIHOS (RRHH/administración: informes de asistencia y tardanzas; el destinatario por defecto de los reportes en `.env.example` es `rrhh@redihos.com`). Los administradores del panel dan de alta los biométricos.

**De dónde viene.** Es una evolución de `Vscode/hikvision_extractor/`. El repositorio nace del tag `v1.6.3-docs` (commit `6bc67a7`) de ese proyecto (README y diseño). En este repo siguen presentes los tags heredados (`v0.0` … `v1.6.3-docs`).

### Qué cambia respecto a `hikvision_extractor`

| Aspecto | `hikvision_extractor` (base) | Este proyecto |
| --- | --- | --- |
| Dispositivo | Un único Hikvision, fijado en `backend/device_config.py` desde `DEVICE_IP`/`DEVICE_USER`/`DEVICE_PASS` (constantes de módulo al importar) | `device_config.py` está borrado. Los aparatos son filas de la tabla `dispositivos` (contraseña cifrada con Fernet), dadas de alta desde Administración, sin reiniciar |
| Protocolo | ISAPI de Hikvision incrustado en el extractor | Contrato de adaptador (`backend/adaptadores/base.py`) con un adaptador por marca; el primero es `backend/adaptadores/hikvision.py` |
| Modelo de datos | Sin sedes ni dispositivos | Tablas `sedes`, `catalogo_modelos`, `dispositivos`, `empleado_credenciales`; `registros_asistencia.dispositivo_id` |
| Identidad del empleado | Igualdad de cadenas `RegistroAsistencia.empleado_id` = `Empleado.employee_id` | Una persona = una fila de `empleados` con una credencial por dispositivo (`empleado_credenciales`) |
| Unicidad de marcas | `(empleado_id, fecha, hora)` | Anclada al número de serie del aparato (migración `e5f6a7b8c9d0`) |
| Extracción | `extractor_hikvision.main()` | `backend/extraccion_service.py` orquesta todos los dispositivos activos aislando fallos; `extractor_hikvision.py` queda como fachada heredada (protegida por pruebas de caracterización) |
| Pruebas | 56 | 327 (verificado con `pytest --collect-only -q`: 327 collected; incluye 47 de caracterización del extractor heredado) |

### Estado

- **Versión:** el README declara `v1.6.2-ui-legibilidad` con base heredada `v1.6.3-docs`; no hay un número de versión propio del producto nuevo (ver Preguntas abiertas).
- **Último commit:** `927e258` (2026-11-12) `docs: ledger al cierre de la Tarea 15`. Rama `main`. Remoto: `https://github.com/b41r0nn/sistema_de_control_de_asistencia.git`.
- **Trabajo en curso (Hito 1, según el ledger `docs/superpowers/plans/2026-11-10-plataforma-multibiometrico-progress.md`):** 15 de 17 tareas hechas. Faltan la **Tarea 16** (fusión de marcas por dispositivo y filtro por sede) y la **Tarea 17** (zona horaria por sede y alerta de reloj desajustado). El encargo original (dar de alta biométricos desde la interfaz sin tocar archivos) está entregado y verificado en navegador (Tarea 14).
- **¿En producción?** Según la documentación, **este proyecto nuevo no está desplegado en producción**: el ledger y la memoria del workspace indican que el trabajo está "sin pushear" y que falta verificar las migraciones contra PostgreSQL "antes de desplegar". El README (sección 9.6) dice que el procedimiento de aprovisionamiento propio se define en el Hito 4. Lo que sí está en producción es `hikvision_extractor` (en `/home/sistemas/hikvision_extractor` del servidor `192.168.1.250`, por copia de archivos, no git). Pasar REDIHOS al producto nuevo en modo local es la Fase 11 del diseño, aún no ejecutada.
- **Alcance de marcas:** solo Hikvision está implementada y verificada en producción (heredada). ZKTeco (push y pull), ESSL, Dahua, Suprema y Anviz son "posibles, no verificadas" (`docs/INTEGRACIONES.md`); el catálogo las siembra con estado `sin_verificar`.

## 2. Stack y versiones

| Componente | Tecnología | Versión | Fuente |
| --- | --- | --- | --- |
| Lenguaje (imagen backend, la que corre en Docker; manda el código) | Python (`python:3.11-slim`) | 3.11 | `backend.Dockerfile`; README línea 31 |
| Lenguaje (entorno local `.venv`, solo pruebas) | Python | 3.12.10 | `.venv/pyvenv.cfg` |
| Lenguaje (según plan/diseño; no coincide con el Dockerfile) | Python | 3.12 | `docs/superpowers/plans/...multibiometrico.md` línea 9 y 76, diseño R6 |
| API | FastAPI, Uvicorn | sin fijar | `requirements.txt` |
| ORM / migraciones | SQLAlchemy, Alembic, psycopg2-binary | sin fijar | `requirements.txt` |
| Validación | pydantic | sin fijar | `requirements.txt` |
| Tareas programadas | APScheduler | sin fijar | `requirements.txt` |
| Auth | python-jose[cryptography], passlib, argon2-cffi | sin fijar | `requirements.txt` |
| Cifrado | cryptography (Fernet) | sin fijar | `requirements.txt`, `backend/crypto_service.py` |
| Rate limiting | slowapi | `>=0.1.0` | `requirements.txt` |
| HTTP al biométrico | requests | `>=2.31.0` | `requirements.txt` |
| Excel | openpyxl | `>=3.1.0` | `requirements.txt` |
| Otros | python-dotenv, holidays, tzdata | sin fijar | `requirements.txt` |
| Pruebas | pytest `>=8.0`, pytest-cov `>=5.0`, httpx `>=0.27` | ver versión | `requirements.txt` |
| Base de datos | PostgreSQL (`postgres:15-alpine`) | 15 | `docker-compose.yml`, `docker-compose.prod.yml` |
| Frontend | Nginx (`nginx:alpine`) + HTML/JS (`frontend/index.html`, `frontend/app.js`) | sin fijar | `frontend.Dockerfile` |
| UI | Tailwind por CDN (según plan/diseño) | no documentado | plan y diseño R6 |
| Orquestación | Docker Compose | no documentado | `docker-compose*.yml` |
| Biométrico | Hikvision vía ISAPI (HTTP Digest) | firmware no documentado | `backend/adaptadores/hikvision.py`, README 4.11 |
| Correo | SMTP configurable desde el panel (tabla `configuracion_correo`) | agnóstico del proveedor | README 5.7 |
| Zona horaria | `America/Bogota` | — | `backend.Dockerfile`, `backend/timezone.py` |
| CI | No hay `.github/workflows` | — | ledger, pendiente 3 |

Nota: `backend.Dockerfile` además de `requirements.txt` ejecuta un segundo `pip install fastapi uvicorn sqlalchemy psycopg2-binary pydantic apscheduler python-dotenv` (redundante).

## 3. Arquitectura y diseño

### Árbol de carpetas (lo relevante)

```text
sistema_de_control_de_asistencia/
├── alembic/                  # migraciones (11 revisiones; cabeza e5f6a7b8c9d0)
│   └── versions/
├── backend/
│   ├── main.py               # API FastAPI, lifespan, CORS, rate limiting, todos los endpoints
│   ├── auth.py               # JWT, Argon2id, RBAC, init_rbac (siembra admin)
│   ├── models.py             # modelos SQLAlchemy
│   ├── database.py           # engine + SessionLocal (exige DATABASE_URL)
│   ├── adaptadores/
│   │   ├── base.py           # contrato: Marcacion, Descarte, Capacidades, ResultadoPrueba, AdaptadorBase
│   │   └── hikvision.py      # adaptador ISAPI
│   ├── extraccion_service.py # orquesta extracción multi-dispositivo con aislamiento de fallos
│   ├── dispositivo_service.py, catalogo_service.py   # altas de dispositivos y siembra del catálogo
│   ├── identidad_service.py, reconciliacion_service.py # identidad por credencial y reconciliación
│   ├── sync_empleados.py     # sincroniza empleados desde el biométrico
│   ├── report_service.py     # Excel, tardanzas, fusión de marcas
│   ├── email_service.py, config_correo_service.py, config_service.py
│   ├── crypto_service.py     # Fernet (falla al importar si falta FERNET_KEY)
│   ├── scheduler.py          # APScheduler
│   ├── device_lock.py, extraction_lock.py  # locks de acceso al aparato y de extracción
│   ├── logging_config.py, timezone.py
├── frontend/                 # index.html, app.js, nginx.conf, assets
├── tests/                    # suite pytest (SQLite en memoria) + fixtures
├── scripts/testing/          # launch_test.bat y run_with_timestamps.py (ver Pendientes: rutas heredadas)
├── docs/
│   ├── INTEGRACIONES.md      # marcas implementadas vs. posibles
│   └── superpowers/{specs,plans}/   # diseño, plan y ledger de progreso
├── extractor_hikvision.py    # fachada/CLI heredada de un solo aparato
├── generar_informe.py        # CLI para generar Excel
├── reset_admin_password.py   # restablece la clave del admin desde .env
├── backup.sh / backup.ps1 / restaurar.bat
├── docker-compose.yml        # desarrollo
├── docker-compose.prod.yml   # producción (HTTPS, backend y BD internos)
├── backend.Dockerfile, frontend.Dockerfile
├── legacy/                   # carpeta vacía en la copia de trabajo
└── .env.example
```

### Diagrama

```mermaid
flowchart LR
    BIO["Biométrico Hikvision (ISAPI)"] --> ADP["Adaptador (backend/adaptadores)"]
    ADP --> EXT["extraccion_service"]
    EXT --> DB[("PostgreSQL")]
    SCH["APScheduler"] --> EXT
    SCH --> SYNC["sync_empleados"]
    SYNC --> ADP
    DB --> API["FastAPI (backend/main.py)"]
    API --> REP["report_service (Excel y tardanzas)"]
    REP --> MAIL["email_service (SMTP)"]
    NGX["Nginx (HTTPS 443)"] -->|"proxy /api/"| API
    USR["Usuario (navegador)"] --> NGX
```

### Flujo de datos

1. Un administrador da de alta una **sede** y un **dispositivo** (tipo, dirección, puerto, usuario, contraseña cifrada con `FERNET_KEY`, sede) desde Administración. Puede probar la conexión y descargar un diagnóstico.
2. El scheduler (`extraccion_periodica`, cada hora en punto de 06:00 a 20:00) o una extracción manual (`POST /api/extraer`) o el backfill de arranque llaman a `extraccion_service.extraer_rango`, que recorre todos los dispositivos activos; si uno falla, los demás se extraen y el fallo se reporta.
3. Cada marca llega como `Marcacion` del contrato, se resuelve la identidad por `(dispositivo, código en equipo)` y se guarda en `registros_asistencia`. Un código desconocido se guarda igual, sin empleado, y aparece en "Marcas sin Empleado Asociado" para reconciliarlo a mano.
4. `sync_empleados` (07:00) consulta los usuarios del aparato y hace upsert en `empleados` (nunca borra).
5. `report_service` calcula tardanzas con `turno_horario` versionado, excluye fines de semana y festivos colombianos (librería `holidays`) y genera el Excel; `email_service` lo envía según la periodicidad configurada.

El arranque (`lifespan` en `backend/main.py`) ejecuta `alembic upgrade head`, puebla festivos, roles/permisos/admin, configuración por defecto y catálogo de modelos, evalúa un backfill en segundo plano (con watchdog `BACKFILL_TIMEOUT_SEC`) y arranca el scheduler.

### Dependencias con otros proyectos

- Hereda el código de `hikvision_extractor`, que sigue siendo el que corre en producción en `192.168.1.250`. Este proyecto no se comunica con él en tiempo de ejecución según la documentación.
- Dirección de ejemplo en `.env.example`/`CORS_ORIGINS`: `192.168.1.250`; el Hikvision de REDIHOS responde en `192.168.1.127:80` según el ledger.

## 4. Bases de datos

| Entorno | Motor | Host | Puerto | BD | Usuario | Contraseña | Definido en |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Docker (dev y prod) | PostgreSQL 15 | servicio `db` (contenedor `hikvision_db`) | 5432 (en dev publicado en el host; en prod solo red interna `hikvision_net`) | `hikvision` | `admin` | variable `POSTGRES_PASSWORD`, definida en `.env` | `.env.example`, `docker-compose*.yml` |
| Pruebas | SQLite en memoria (`StaticPool`) | — | — | — | — | — | `tests/conftest.py` |

La aplicación lee `DATABASE_URL` (variable definida en `.env`; contiene la contraseña) y falla al arrancar si falta (`backend/database.py`). El README menciona que en desarrollo local se puede usar `sqlite:///./test.db`, pero ver Problemas conocidos (migraciones sobre SQLite).

**Tablas** (nombres reales de `backend/models.py`): `turnos`, `turno_horario`, `empleados`, `empleado_credenciales`, `festivos`, `registros_asistencia`, `sedes`, `catalogo_modelos`, `dispositivos`, `configuracion`, `configuracion_correo`, `permisos`, `roles`, `rol_permiso`, `usuarios`.

Claves del modelo nuevo:
- `dispositivos`: `sede_id`, `tipo`, `nombre`, `direccion`, `puerto` (default 80), `usuario`, `password_cifrada`, `numero_serie` (único), `estado_compatibilidad`, `activo`, `ultima_marcacion` y tres columnas de última prueba (`ultima_prueba_en`, `ultima_prueba_ok`, `ultima_prueba_mensaje`).
- `empleado_credenciales`: único por `(dispositivo_id, codigo_en_equipo)`.
- `registros_asistencia.dispositivo_id`: sigue **nullable** (ver sección 9).
- `catalogo_modelos`: `tipo`, `marca`, `modelo`, `firmware`, `estado` (`verificado`, `en_pruebas`, `sin_verificar`), `notas`.
- La restricción de unicidad de `registros_asistencia` vive solo en las migraciones, no en `models.py` (divergencia heredada; `tests/conftest.py`/el arnés la crea a mano).

**Migraciones.** Alembic (`alembic.ini`, `alembic/env.py` toma `DATABASE_URL`). Se aplican solas al arrancar el backend (`command.upgrade(alembic_cfg, "head")`) o a mano: `docker compose -f docker-compose.prod.yml exec backend alembic upgrade head`. Cabeza actual: `e5f6a7b8c9d0`. Las cinco nuevas: `a1b2c3d4e5f6` (sedes y catálogo), `b2c3d4e5f6a7` (dispositivo), `c3d4e5f6a7b8` (registros con dispositivo; **lee `DEVICE_IP`, `DEVICE_USER`, `DEVICE_PASS` y `FERNET_KEY` una vez** para crear el dispositivo heredado), `d4e5f6a7b8c9` (credenciales), `e5f6a7b8c9d0` (unicidad por serie).

**Respaldos.** `backup.sh` / `backup.ps1` vuelcan con `pg_dump` a `backups/hikvision_latest.sql` (siempre sobrescribe) y copian `.env` a `backups/.env.backup`; `backup.sh` además copia a `~/backups_redihos` (ruta fija a propósito). Restauración: `docker compose exec -T db psql -U admin -d hikvision < backups/hikvision_latest.sql`. **La `FERNET_KEY` es imprescindible**: una copia de la BD sin ella no permite recuperar las contraseñas de los biométricos (diseño §7.7). `backups/` está en `.gitignore`.

**Persistencia fuera de la BD:** volumen Docker `pgdata`; logs en `/app/logs/app.log` dentro del contenedor backend.

## 5. Configuración del entorno

Este repositorio solo tiene `.env.example`; no hay `.env` real en la copia de trabajo (por eso no hay credenciales del aparato en esta máquina).

| Variable | Obligatoria | Propósito | Dónde se lee |
| --- | --- | --- | --- |
| `DATABASE_URL` | Sí | URL de conexión a la BD (falla al arrancar si falta) | `backend/database.py`, `alembic/env.py` |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Sí (Docker) | Credenciales y nombre de la BD de PostgreSQL | `docker-compose*.yml` |
| `FERNET_KEY` | Sí | Clave Fernet; cifra la contraseña SMTP y las de los dispositivos (falla al importar si falta) | `backend/crypto_service.py`, migración `c3d4e5f6a7b8` |
| `SECRET_KEY` | Sí | Firma de los JWT | `backend/auth.py:18` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No (480) | Duración del token | `backend/auth.py:25` |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | No (defaults `admin`/`admin`) | Usuario admin inicial sembrado por `init_rbac`; nace con cambio de contraseña obligatorio | `backend/auth.py:151-158`, `reset_admin_password.py` |
| `REPORTES_USERNAME`, `REPORTES_PASSWORD` | No | Usuario opcional de solo consulta de informes (no está en `.env.example`) | `backend/auth.py:168-177` |
| `CORS_ORIGINS` | No (`http://192.168.1.250,http://localhost`) | Orígenes CORS, separados por coma | `backend/main.py:207` |
| `BACKFILL_TIMEOUT_SEC` | No | Techo del backfill de arranque, en segundos; 0 desactiva el watchdog | `backend/main.py:155`. **Efectivo si no se define: 600** (`os.getenv(..., "600")`). `.env.example` documenta 3600 y trae la línea sin comentar (`BACKFILL_TIMEOUT_SEC=3600`), así que quien copie `.env.example` obtiene 3600. El código manda: sin la variable, 600 |
| `MARCA_FUSION_MINUTOS` | No (2) | Ventana de fusión de marcas en el Excel | `backend/report_service.py:312` |
| `REPORT_RECIPIENTS` | No | Destinatarios iniciales de reportes | `backend/config_service.py:15` |
| `REPORTE_SEMANAL_DIA/HORA/MINUTO`, `REPORTE_MENSUAL_DIA/HORA/MINUTO` | No | Valores iniciales de periodicidad (no están en `.env.example`) | `backend/config_service.py:16-21` |
| `LOG_DIR` | No (`/app/logs`) | Carpeta del log rotativo | `backend/logging_config.py:29` |
| `DEVICE_IP`, `DEVICE_USER`, `DEVICE_PASS` | Solo al migrar desde instalación anterior | Los lee **una vez** la migración `c3d4e5f6a7b8`; después sobran | `alembic/versions/c3d4e5f6a7b8_registros_dispositivo.py` |
| `DEFAULT_TURNO_ENTRADA`, `DEFAULT_TOLERANCIA_MINUTOS` | No | Deprecadas; ya no se usan para tardanzas | `.env.example` |
| `SMTP_*` | No | Deprecadas; el SMTP se configura en el panel y se guarda cifrado en `configuracion_correo` | `.env.example` |

Los biométricos **ya no se configuran en el `.env`**: se dan de alta en Administración → Dispositivos.

```env
# .env de ejemplo (valores ficticios)
# Usuario y BD son los de .env.example (no son secretos); los comandos de la sección 8 los usan
DATABASE_URL=postgresql://admin:cambia-esto@db:5432/hikvision
POSTGRES_USER=admin
POSTGRES_PASSWORD=cambia-esto
POSTGRES_DB=hikvision
BACKFILL_TIMEOUT_SEC=3600
FERNET_KEY=cambia-esto-genera-una-clave-fernet-real
SECRET_KEY=cambia-esto-genera-una-clave-jwt-real
ACCESS_TOKEN_EXPIRE_MINUTES=480
ADMIN_USERNAME=admin
ADMIN_PASSWORD=cambia-esto
REPORT_RECIPIENTS=rrhh@example.local
MARCA_FUSION_MINUTOS=2
CORS_ORIGINS=http://localhost,https://localhost
```

Generar las claves reales (comandos del `.env.example`):
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` y `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

## 6. Puesta en marcha

### Prerrequisitos

- Git, Docker con Docker Compose, y Python (solo para pruebas locales). Versión: el contenedor corre **3.11** (`backend.Dockerfile`, y el README línea 31 también dice 3.11); el `.venv` de esta máquina y el plan/diseño usan **3.12** (`.venv/pyvenv.cfg`: 3.12.10). El código es la fuente de verdad: producción es 3.11; la suite se ha corrido con 3.12.10. Para evitar sorpresas, usar 3.11 o 3.12 (no se probó otra).
- Acceso al repositorio `https://github.com/b41r0nn/sistema_de_control_de_asistencia.git` (el ledger dice que el trabajo reciente está sin pushear; ver Preguntas abiertas).

### Opción A: solo correr la suite (no necesita Docker ni PostgreSQL)

1. Clonar y entrar: `git clone https://github.com/b41r0nn/sistema_de_control_de_asistencia.git` y `cd sistema_de_control_de_asistencia`.
2. Crear el entorno virtual e instalar dependencias:
   - Windows: `python -m venv .venv` y `.venv\Scripts\python.exe -m pip install -r requirements.txt`
   - Linux: `python3 -m venv .venv` y `.venv/bin/pip install -r requirements.txt`
3. Ejecutar: `.venv/Scripts/python.exe -m pytest tests/ -q` (Windows) o `.venv/bin/python -m pytest tests/ -q`. Esperado según el ledger: **327 passed**. `tests/conftest.py` fija las variables de entorno necesarias.

### Opción B: levantar la aplicación con Docker

> **Biométrico real en desarrollo.** A diferencia de `hikvision_extractor`, aquí no hay `DEVICE_IP` por defecto: los aparatos son filas de la tabla `dispositivos` y una base nueva no tiene ninguno, así que el scheduler (se arranca siempre: `backend/main.py:194`, `start_scheduler()`; extracción cada hora de 06:00 a 20:00 y `sync_empleados` a las 07:00) no consulta nada. El riesgo aparece si se da de alta en Administración la IP del biométrico real (`192.168.1.127`), si se restaura una base de producción, o si el `.env` conserva `DEVICE_IP`/`DEVICE_USER`/`DEVICE_PASS` de una instalación anterior (los lee una vez la migración `c3d4e5f6a7b8` y crea el dispositivo). En desarrollo, dar de alta solo una IP de pruebas (por ejemplo `192.0.2.10`, de la red de documentación) o desconectarse de la LAN. Desactivar el scheduler: no documentado (no hay variable ni flag en el código).

1. Obtener el código (paso 1 anterior).
2. Crear el `.env`: `cp .env.example .env` y reemplazar los marcadores `<...>` por valores reales (generar `FERNET_KEY` y `SECRET_KEY` con los comandos de la sección 5; la contraseña de PostgreSQL debe ser la misma en `DATABASE_URL` y `POSTGRES_PASSWORD`).
3. Desarrollo: `docker compose up -d --build`. Publica la API en `http://localhost:8000` (docs en `http://localhost:8000/docs`) y el frontend en el puerto 3000 del host. El backend arranca con `--reload` y monta el código como volumen.
   - **Ojo con el panel web en este modo.** El README 9.2 dice `http://localhost:3000`, pero **no funciona tal cual** (leído en `docker-compose.yml`, `frontend/nginx.conf` y `frontend.Dockerfile`; no se levantó Docker para comprobarlo): `3000:80` entra al `server` del puerto 80, que responde `301 → https://$host$request_uri`. Ese destino es `https://localhost/` (puerto 443) y el compose de desarrollo **no publica el 443**, así que el navegador no conecta. El `nginx.conf` va horneado en la imagen (no es un volumen), y el panel usa la ruta relativa `/api` (`frontend/app.js:6`), por lo que además necesita pasar por ese nginx. Hay dos formas de abrir el panel en local:
     - **Recomendada (sin tocar archivos):** usar el compose de producción en la máquina local: `docker compose -f docker-compose.prod.yml up -d --build` y abrir `https://localhost`. Requiere los puertos 80 y 443 libres. El certificado autofirmado se genera solo al construir la imagen (no falta ningún paso), pero su SAN es `192.168.1.250`/`127.0.0.1`, no `localhost`: el navegador mostrará advertencia; aceptar la excepción (o abrir `https://127.0.0.1`). En este modo la API **no** se publica en `:8000`; se alcanza solo por `https://localhost/api/` y no hay bind mounts (cada cambio de código exige reconstruir).
     - **Alternativa (inferencia, no probada):** añadir `"443:443"` a `ports` del servicio `frontend` en `docker-compose.yml` y abrir `https://localhost`, conservando `--reload` y los volúmenes de desarrollo. Con `--build` no hace falta nada más.
     - Para solo probar la API sin panel, `http://localhost:8000/docs` sí funciona en dev.
4. Las migraciones, la siembra de festivos, roles/permisos, usuario admin, configuración y catálogo corren solas en el arranque (`lifespan`). No hay paso manual de migración ni de superusuario: el admin se crea con `ADMIN_USERNAME`/`ADMIN_PASSWORD` y debe cambiar la contraseña en el primer login.
5. Verificar: `curl http://localhost:8000/health` (solo en dev, donde el 8000 está publicado; en el compose de producción usar `curl -k https://localhost/api/...` o `docker compose -f docker-compose.prod.yml ps` para ver el healthcheck, que llama a `/health` dentro del contenedor) y abrir el panel según el aviso del paso 3. Primer ingreso: usuario `ADMIN_USERNAME` y contraseña `ADMIN_PASSWORD` del `.env`; pedirá cambiarla. En Administración, crear una sede y dar de alta el biométrico (probar conexión y descargar diagnóstico).
6. Producción (según README 9.3): `docker compose -f docker-compose.prod.yml build --no-cache` y `docker compose -f docker-compose.prod.yml up -d`. Frontend por HTTPS (80 redirige a 443, certificado autofirmado generado al construir la imagen para la IP `192.168.1.250`); este proyecto **no está desplegado**, así que no hay certificado de la CA interna: en `hikvision_extractor` producción monta el de `REDIHOS CA Interna` desde `/home/sistemas/pki` mediante el compose del servidor (no el del repo), y si este proyecto lo sustituye habrá que replicar ese montaje; backend y PostgreSQL no se exponen. Ojo: **el frontend no usa bind mount en producción**; tras cambiar `index.html`/`app.js` hay que reconstruir la imagen del frontend.

Diferencias Windows/Linux: los scripts de respaldo son `backup.ps1` (Windows) y `backup.sh` (Linux/WSL). `backup.ps1` se ejecuta con `powershell -ExecutionPolicy Bypass -File backup.ps1`.

## 7. Problemas conocidos y solución

| Síntoma | Causa probable | Solución |
| --- | --- | --- |
| El backend no arranca: "DATABASE_URL no está configurada" | Falta `DATABASE_URL` (sin fallback por diseño) | Definirla en `.env` |
| El backend falla al importar con "FERNET_KEY no está configurada" | `crypto_service` falla al importar si falta la clave | Definir `FERNET_KEY` |
| Tras restaurar la BD no se descifran las contraseñas de los biométricos | Se restauró la BD sin la `FERNET_KEY` original | Conservar y restaurar el `.env`/la clave junto con la BD (`backups/.env.backup`) |
| Los cambios del frontend no se ven en producción | La imagen hornea los estáticos; recrear el contenedor no basta | `docker compose -f docker-compose.prod.yml build frontend` y `up -d frontend` |
| Crash-loop del backend tras una migración nueva en un servidor con índices ya creados | Los índices preexistentes (creados por SQLAlchemy) chocan | Las migraciones deben ser idempotentes (`if_not_exists=True`), como en `c9d1e2f3a4b5` (memoria `hikvision-prod-deploy`) |
| El backfill mata el proceso y el contenedor se reinicia | El watchdog supera `BACKFILL_TIMEOUT_SEC` | Subir el valor o revisar el estado del biométrico; el siguiente arranque retoma desde el último día exitoso |
| Un reporte no calcula tardanzas de un empleado | El empleado no tiene `turno_id` o el turno no tiene horario (`HorarioNoConfiguradoError`) | Asignar turno y horario |
| Una marca aparece en "Marcas sin Empleado Asociado" | El código del equipo no tiene credencial | Asociarlo a un empleado desde esa pantalla (acto humano, no se adivina por nombre) |
| Pruebas que cuentan toda una tabla dependen del orden | La suite heredada fuga filas entre módulos | Acotar la aserción al dispositivo o al día (ledger) |
| `alembic` sellado contra la base equivocada en pruebas de migración | `alembic/env.py` sobrescribe `sqlalchemy.url` con `DATABASE_URL` | Fijar `DATABASE_URL` **antes** de sellar (`tests/ayuda_migraciones.py`) |
| Pruebas de `downgrade` apuntan a otra migración al añadir una nueva | `-1` es relativo a `head` | Fijar siempre la revisión destino |
| `http://localhost:3000` no abre el panel en desarrollo (README 9.2) | `nginx.conf` redirige el puerto 80 a `https://localhost/` (443) y `docker-compose.yml` no publica el 443 | Ver Puesta en marcha, Opción B paso 3 |
| Advertencia de certificado en el navegador | Certificado autofirmado | Aceptar la excepción o instalar el certificado (README 7.2) |
| Un error de `requests` expone la URL del aparato | Los errores incrustan URL y contexto | El adaptador ya redacta toda credencial en los mensajes de `ResultadoPrueba`; mantener esa regla |
| Un cambio en Hikvision de un solo aparato rompe pruebas de caracterización | Protegen el comportamiento heredado | Las 47 de caracterización deben pasar **sin modificarse**; solo dos están autorizadas a cambiar (Tareas 15 y 17) |

## 8. Comandos útiles

```bash
# Pruebas (SQLite en memoria; sin Docker). Esperado: 327 passed
.venv/Scripts/python.exe -m pytest tests/ -q
python -m pytest tests/ -v --cov=backend --cov=extractor_hikvision --cov-report=term-missing   # con cobertura (README 10.6)

# Lint: no documentado (no hay ruff.toml ni configuración de linter)

# Informe Excel manual
python generar_informe.py --start 2026-07-01 --end 2026-07-31 --output reporte.xlsx

# Logs
docker compose -f docker-compose.prod.yml logs -f backend
docker compose -f docker-compose.prod.yml logs -f frontend
docker exec hikvision_backend tail -f /app/logs/app.log

# Migraciones a mano
docker compose -f docker-compose.prod.yml exec backend alembic upgrade head

# Base de datos
docker compose exec db psql -U admin -d hikvision

# Restablecer la contraseña del admin (lee ADMIN_USERNAME/ADMIN_PASSWORD del .env)
python reset_admin_password.py

# Respaldo
bash backup.sh                                   # Linux/WSL
powershell -ExecutionPolicy Bypass -File backup.ps1   # Windows
```

- **Extracción manual por API:** `POST /api/auth/login` y luego `POST /api/extraer` con `{"fecha_inicio": ..., "fecha_fin": ...}` (rango máximo 365 días; 5 req/min). Ejemplos completos en README 10.2.
- **Estado del sistema:** `GET /api/status`.
- **Endpoints de sedes y dispositivos:** `/api/sedes`, `/api/dispositivos`, `/api/dispositivos/{id}/probar`, `/api/dispositivos/{id}/diagnostico`, `/api/tipos-biometrico`.
- **Despliegue a producción:** el README (9.3 a 9.5) describe `docker compose -f docker-compose.prod.yml build/up`. La guía de despliegue completa heredada fue retirada de este repo y la propia está planificada para el Hito 4. La receta real del proyecto base (`hikvision_extractor`) es: `scp` de los archivos cambiados al servidor por el alias SSH `sysadmin-prod` → `docker compose -f docker-compose.prod.yml build <servicio>` → `up -d <servicio>`; el directorio de producción no es un clon de git. Para este proyecto nuevo no hay despliegue documentado.

## 9. Pendientes y deuda técnica

Origen: ledger `docs/superpowers/plans/2026-11-10-plataforma-multibiometrico-progress.md`, plan, diseño y código.

1. **Tarea 16** (plan): `_fusionar_marcas_por_empleado_dia` en `backend/report_service.py` agrupa por `(nombre, fecha)`; debe pasar a `(dispositivo, credencial, fecha)`, aplicando la ventana de 2 minutos por dispositivo y nunca entre dispositivos, más filtro de sede. Es la tarea más peligrosa: equivocarse destruye marcas de salida.
2. **Tarea 17** (plan): completar la zona horaria desde la sede y alertar si el reloj del aparato se desvía más de 5 minutos. Autoriza cambiar la prueba de caracterización `test_normalize_descarta_el_desfase_horario_y_guarda_la_hora_de_pared`.
3. **Verificar las cinco migraciones contra PostgreSQL** (la más importante): solo se probaron en SQLite. `batch_alter_table` y `postgresql_nulls_not_distinct=True` (PostgreSQL 15+) se comportan distinto. Ya mordió una vez (`server_default` booleano). Receta pendiente: levantar PostgreSQL en Docker, aplicar la cadena completa desde la baseline con datos de prueba y comparar con `models.py`.
4. **Alerta de extracción incompleta por truncamiento**: el camino nuevo (`extraer_todos`) no la emite porque el contrato no expone totales (el viejo comparaba `totalMatches`). A recuperar en la Tarea 17 o refinando el contrato.
5. **Extracción autenticada contra el Hikvision real** sin comprobar (no hay `.env` en la copia de trabajo). Falta comprobar que `fecha` y `hora` salgan idénticas a las del extractor viejo para el mismo día.
6. **Fixture sintético**: `tests/fixtures/isapi_respuesta.json` no es una captura real; conviene partirlo en captura real y casos límite sintéticos.
7. **Sin CI**: no hay `.github/workflows`; el diseño pedía dejar el pipeline de pruebas corriendo en la Fase 0.
8. **`registros_asistencia.dispositivo_id` sigue nullable** y `identidad_service._resolver_sin_dispositivo` sigue vivo. Vencen al retirar el camino viejo `extractor_hikvision.save_to_db`/`normalize`/`main` (hoy sin uso en producción pero protegido por la caracterización). Es una limpieza aparte que conviene acordar antes de hacerla; borraría buena parte de `tests/test_caracterizacion_hikvision.py`.
9. **`models.py` no declara la restricción de unicidad** de `registros_asistencia` (solo las migraciones).
10. **Pantalla de reconciliación** (Tarea 9) sin ver con datos reales.
11. **Variables deprecadas** en `.env.example` (`DEFAULT_TURNO_ENTRADA`, `DEFAULT_TOLERANCIA_MINUTOS`, `SMTP_*`): "se eliminarán en una migración futura".
12. **README desactualizado** en varios puntos (ver Preguntas abiertas): describe 56 tests, un listado de `tests/` parcial y no incluye los módulos nuevos en la estructura.
13. **Pendientes operacionales del README 14:** rotar credenciales de producción, verificar el SMTP real, y confirmar que todos los empleados activos tienen `turno_id`.
14. **Hitos 2 a 4** (marcas adicionales, nube/agente local/pasarela, distribución): solo planificados a nivel de fase en el plan. Dependen de decisiones pendientes: nombre del producto y visibilidad del repo, alojamiento y presupuesto de la nube, modelo de cobro y fecha del préstamo de equipos.
15. **README 9.2 incorrecto** (`http://localhost:3000` no funciona con el nginx HTTPS actual) y **`scripts/testing/launch_test.bat`** tiene fija la ruta de `hikvision_extractor` (`WD=...\hikvision_extractor`), no la de este repo.
16. **`backup.sh`**: la ruta secundaria `~/backups_redihos` está fijada a propósito hasta definir el respaldo permanente del despliegue (comentario del script). `restaurar.bat` hace `git reset --hard v0.0` (tag heredado); descarta cambios locales.

## Preguntas abiertas

- ¿Se quiere una forma de desactivar el scheduler en desarrollo (variable o flag)? Hoy `no documentado`: `start_scheduler()` se llama sin condición.
1. **¿Está desplegado en algún servidor?** Las docs solo dicen que no hay push y que falta verificar PostgreSQL; no hay registro explícito de un despliegue de este proyecto.
2. **¿El remoto de GitHub contiene los commits recientes?** La memoria/ledger dicen "sin pushear"; no se pudo comprobar contra el remoto.
3. **Número de versión del producto nuevo:** el README sigue en `v1.6.2-ui-legibilidad`; no hay versión propia. Nombre definitivo del producto sin decidir (el plan usa un nombre provisional).
4. **Python 3.11 vs 3.12 (resuelto, queda decidir):** el Dockerfile y el README dicen 3.11; el plan/diseño y el `.venv` local, 3.12. Manda el Dockerfile (3.11 en ejecución). ¿Se unifica la versión?
5. **`BACKFILL_TIMEOUT_SEC` (resuelto):** el código usa 600 sin variable; `.env.example` trae 3600 activo. ¿Cuál es el valor deseado?
6. **Panel en desarrollo (resuelto por lectura, no probado con Docker):** `http://localhost:3000` redirige a `https://localhost/` y el 443 no está publicado en dev; ver Puesta en marcha. Falta confirmar en una máquina con Docker que `docker-compose.prod.yml` en local o el añadido `443:443` funcionan.
7. **Linter / formato:** no hay configuración documentada.
8. **Versiones exactas de dependencias** (`requirements.txt` sin fijar salvo `requests`, `openpyxl`, `slowapi` y las de pruebas) y de Docker Compose: no documentadas.
9. **Firmware/modelo del Hikvision de REDIHOS:** no documentado.
10. **Procedimiento de despliegue propio de este proyecto** (Hito 4) y su relación con el despliegue de `hikvision_extractor` en `192.168.1.250` (mismo servidor expone 80/443 con ese proyecto según la memoria del workspace): no documentado.
11. **Carpeta `legacy/`:** está vacía en la copia de trabajo; no se documenta su propósito.
12. **README 9.1 / ledger:** la guía de despliegue completa se retiró; el README sigue refiriéndose a ella.
