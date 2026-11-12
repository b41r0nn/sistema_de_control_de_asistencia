# Ledger — Plataforma multi-biométrico

**Plan:** [`2026-11-10-plataforma-multibiometrico.md`](2026-11-10-plataforma-multibiometrico.md)
**Diseño:** [`../specs/2026-11-10-plataforma-multibiometrico-design.md`](../specs/2026-11-10-plataforma-multibiometrico-design.md)

**Última sesión:** 2026-11-12 · **Rama:** `main` · **Sin pushear**
**Estado:** Fases 0, 1, 1b, 2, 3 cerradas; **Fase 4 empezada (Tarea 15 hecha)**.
El encargo original está entregado. **Faltan solo las Tareas 16 y 17 para
cerrar el Hito 1.**

---

## Cómo retomar

```bash
cd sistema_de_control_de_asistencia
.venv/Scripts/python.exe -m pytest tests/ -q          # debe dar 327 passed
```

El entorno virtual está montado (`.venv/`, ignorado por git) con
`requirements.txt`. La suite usa SQLite en memoria; **no** necesita PostgreSQL
ni Docker.

Antes de dar por hecho nada, `git log --oneline` y `git status`. El árbol
quedó limpio.

---

## Hito 1 — tareas

| # | Tarea | Estado | Commit |
| --- | --- | --- | --- |
| 1 | Repositorio nuevo | ✅ | `de46ca2` y anteriores |
| 2 | Caracterización del extractor | ✅ | `7f8e6e9` |
| — | Resolver los choques con el contrato | ✅ | `33a97d6` |
| 3 | `Sede` y `CatalogoModelo` | ✅ | `da1e1ba` |
| 4 | `Dispositivo` con contraseña cifrada | ✅ | `fcaf9ac` |
| 5 | `dispositivo_id` + migración de datos | ✅ | `957b13f` |
| 6 | `EmpleadoCredencial` | ✅ | `02fa53a` |
| 7 | Resolución en el núcleo | ✅ | `9a9bab8` |
| 8 | Unicidad por número de serie | ✅ | `4fb9e83` |
| 9 | `sync_empleados` y reconciliación | ✅ | `c31c6fe` |
| 10 | Contrato de adaptador | ✅ | `7b165c9` |
| 11 | Adaptador Hikvision, borrar `device_config.py` | ✅ | `8102667` |
| 12 | API de sedes y dispositivos | ✅ | `38df60b` |
| 13 | Prueba de conexión con diagnóstico | ✅ | `9b1f24f` |
| 14 | Pantallas de Administración | ✅ | `d0c51b8` |
| 15 | Orquestación multi-dispositivo | ✅ | `37fde81` |
| **16** | **Fusión por dispositivo y filtro de sede** | **⏭ siguiente** | — |
| 17 | Zona horaria y reloj desajustado | pendiente | — |

Suite: **327 en verde**. Las **47 de caracterización** pasan **sin
modificarse** en todos los commits, incluida la Fase 2: ni la excepción
autorizada hizo falta. De los 56 heredados quedan **55**: la Tarea 11
retiró `test_main_no_muta_globales_del_modulo`, que afirmaba que existían
las constantes que esa misma tarea ordena borrar. La Tarea 12 actualizó dos
de `test_auth.py` que enumeraban los permisos a mano.

Migraciones: cabeza en **`e5f6a7b8c9d0`**. Cinco nuevas, todas con prueba que
corre Alembic de verdad: `a1b2c3d4e5f6`, `b2c3d4e5f6a7`, `c3d4e5f6a7b8`,
`d4e5f6a7b8c9`, `e5f6a7b8c9d0`.

---

## Lo que hay que saber antes de tocar la Tarea 10

### Los dos choques ya están resueltos — no volver a abrirlos

Están en §7.4.1, §7.4.2 y §7.4.3 del diseño, y en el contrato de la Tarea 10
del plan:

1. **Hora ilegible** → `Descarte(crudo, motivo)`, informado por el mismo canal
   que la alerta de extracción incompleta. Deja de guardarse como fila con
   `fecha` NULL.
2. **`Marcacion` lleva `nombre_reportado`**, opcional, con el mismo estatuto
   que `crudo`: el núcleo nunca lo mira para decidir. Ninguna consulta filtra,
   agrupa ni une por él.
3. De las pruebas de caracterización, **solo dos** están autorizadas a cambiar,
   y en tareas distintas: la de la fila con fecha NULL en la **Tarea 15** —no
   en la 11, corregido al cerrarla— y la del desfase horario en la **Tarea
   17**.

### Dos deudas que NO vencieron en la Tarea 15 — ahora dependen de retirar el camino viejo

Se preveía cerrarlas en la Tarea 15. No se pudo, con razón, y los comentarios
del código ya lo explican:

- **`RegistroAsistencia.dispositivo_id` sigue nullable.** El camino nuevo
  (`extraccion_service`) escribe siempre un id real, pero `save_to_db` -el
  camino heredado que la caracterización protege- aún puede escribir nulo.
  Ponerlo `NOT NULL` ahora rompería ~9 pruebas de caracterización.
- **`identidad_service._resolver_sin_dispositivo`** sigue existiendo por lo
  mismo: mientras haya un camino que escriba nulo, el respaldo hace falta.

**Las dos vencen cuando se retire `extractor_hikvision.save_to_db`/`normalize`/
`main`** (el camino viejo de un solo aparato, hoy bypasseado en producción pero
vivo para la caracterización). Esa retirada es una tarea de limpieza aparte,
NO parte de la Fase 4, y borraría buena parte de `test_caracterizacion_hikvision.py`
— conviene acordarla explícitamente antes de hacerla.

### Trampas del entorno de pruebas, ya pagadas

- **`tests/ayuda_migraciones.py`**: hay que fijar `DATABASE_URL` **antes** de
  sellar con Alembic. `alembic/env.py` sobrescribe `sqlalchemy.url` con esa
  variable; sellar con ella apuntando a otra parte sella la base equivocada y
  el `upgrade` siguiente corre la baseline heredada y choca.
- **Las pruebas de `downgrade` fijan su revisión destino**, nunca `-1`. Un
  `-1` es relativo a `head` y apunta a otra migración en cuanto se añade una.
- **La suite heredada fuga filas entre módulos** (documentado en
  `tests/test_caracterizacion_hikvision.py`). Una aserción que cuente toda una
  tabla depende del orden: acotarla al dispositivo o al día.
- **`models.py` no declara la restricción de unicidad** de
  `registros_asistencia`; vive solo en las migraciones. Divergencia heredada,
  no introducida aquí. El arnés de pruebas la crea a mano para compensar.

---

## Pendientes abiertos

### 0. La alerta de extracción incompleta por truncamiento — NUEVO en T15

El camino viejo comparaba `len(raw) < totalMatches` del aparato y llamaba a
`config_service.add_alerta_extraccion`. El camino nuevo (`extraer_todos`) NO la
emite, porque el contrato del adaptador no expone totales. Los descartes cubren
"marcas que no se pudieron procesar", pero no "el aparato tenía más y truncó".
A recuperar en la Tarea 17, o como refinamiento del contrato.

### 1. Verificación contra PostgreSQL — la más importante

**Ninguna de las cinco migraciones se ha probado contra PostgreSQL.** Docker
Desktop estuvo apagado toda la sesión. La suite corre sobre SQLite, y eso
**no es el mismo camino**:

- `batch_alter_table` **recrea la tabla** en SQLite y emite un `ALTER` normal
  en PostgreSQL. Las migraciones `c3d4e5f6a7b8` y `e5f6a7b8c9d0` lo usan.
- `postgresql_nulls_not_distinct=True` es de PostgreSQL 15+ y **SQLite lo
  ignora**, así que la suite no ejercita la semántica que protege las marcas
  sin código.
- Ya mordió una vez: en la Tarea 4, un `server_default` de `"1"` sobre una
  columna booleana pasaba en SQLite y **PostgreSQL lo habría rechazado**. Se
  corrigió a `text("true")`.

Receta pendiente: levantar `postgres:16` en Docker, aplicar la cadena completa
desde la baseline con datos de prueba, y comparar el esquema resultante con
`models.py`.

### 2. El fixture de caracterización sigue sintético

`tests/fixtures/isapi_respuesta.json` no es una captura del biométrico. Está
documentado en su propio `_nota` y en el docstring del módulo. Cuando haya
acceso al aparato, lo honesto es **partirlo en dos**: captura real para la
forma, y casos límite sintéticos aparte — tres de sus nueve casos (hora
inválida, duplicado exacto, par `(5,150)`) **no pueden venir de una captura
real**.

### 3. Sin CI en el repositorio

No hay `.github/workflows`. El diseño pedía «dejar el pipeline de pruebas
corriendo» en la Fase 0, pero ningún paso de las Tareas 1 ni 2 lo incluye, así
que no se tocó.

### 4. La extracción autenticada contra el aparato real

Último criterio de aceptación de la Fase 2 sin cumplir. El Hikvision responde
en `192.168.1.127:80` y acepta la URL que construye el adaptador —se verificó
que rechaza con HTTP 401 y que el error se traduce bien—, pero **no hay `.env`
en esta copia**, así que no hay credenciales, ni una base con el dispositivo
dado de alta. Falta comprobar que `fecha` y `hora` salen **idénticas** a las
del extractor viejo para el mismo día.

### 5. ~~Las pantallas no se han abierto en un navegador~~ — HECHO

Cerrado en la Tarea 14. Se levantó la aplicación real en local (SQLite sellada
en `head`, frontend montado sobre la propia app para que `const API = '/api'`
resuelva en el mismo origen) y se recorrió entero: login, cambio de contraseña,
crear sede, dar de alta el biométrico, probar conexión y descargar el
diagnóstico. Sin un error en consola. **La receta está en el commit `d0c51b8`**
por si hay que repetirla.

Queda sin ver la pantalla de reconciliación de la Tarea 9 con datos reales.

---

## Decisiones tomadas por delegación, para revisar si no convencen

Están todas escritas en los commits y en el diseño. Las que se apartan de la
letra del plan:

- **`CatalogoModelo` tiene `tipo` y `notas`** sobre lo que listaba el plan.
  `tipo` une la fila con el adaptador (lo necesita la Tarea 12); `notas`
  sostiene el criterio de la Fase 11 de que nada figure como verificado sin
  evidencia escrita.
- **La semilla del catálogo no va en una migración**, va en
  `catalogo_service.init_catalogo`, idempotente y en cada arranque, como
  `init_rbac`. Así cada marca nueva entra sin migración y el estado que se
  toque desde la interfaz no se pierde en el reinicio.
- **`Dispositivo` tiene `activo`, `nombre` y tres columnas de última prueba**
  en lugar del único `ultima_prueba` del plan.
- **`Marcacion` conserva el nombre en los eventos no-auth**, al contrario que
  `normalize`, que lo borra. Allí el nombre decidía qué se guardaba; en el
  contrato el filtro lo hace `tipo`, así que el nombre puede conservarse para
  diagnóstico sin afectar al cálculo.
- **El adaptador redacta toda credencial** de cualquier texto que vaya a un
  `ResultadoPrueba`. Se encontró una filtración real: los errores de
  `requests` incrustan la URL y el contexto, y ese mensaje se persiste en
  `Dispositivo.ultima_prueba_mensaje`.
- **Los fixtures compartidos de `conftest.py` crean sede, dispositivo y
  credencial.** Con el modelo nuevo, un empleado sin credencial es
  correctamente irresoluble; unos datos de muestra sin aparato ya no
  describen un sistema válido. Las aserciones heredadas no se tocaron.
