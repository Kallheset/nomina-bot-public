# nomina-bot

Sistema de seguimiento y auditoría de nómina para repartidores FLiiTS / Glovo.

El proyecto es una aplicación **monolítica, cohesiva y robusta basada 100% en Django**. Hemos completado la migración masiva y dejado atrás la etapa experimental híbrida. 

- **Django + HTMX + Tailwind CSS** sirven la UI/dashboard principal.
- **Django ORM** y Celery manejan la persistencia en PostgreSQL y los background jobs (webhook de Telegram).
- Las reglas de negocio operan mediante servicios sincrónicos desacoplados de las vistas.

## Estado actual

| Área | Realidad actual |
|------|-----------------|
| UI / Dashboard | Django, HTMX, Tailwind CSS (`nomina/dashboard`, `nomina/templates`) |
| Bot Telegram | Integración nativa a través de `nomina.bot` |
| Servicios de negocio | Reglas puras en `nomina.core.services`, sin acoplamiento a HTTP |
| DB | PostgreSQL gestionado por migraciones de Django |
| Tests | Pytest + pytest-django. TDD estricto con aislamiento nativo |

## Lectura rápida para portfolio / CV

| Punto | Resumen |
|-------|---------|
| Problema | Controlar nómina, anticipos, retos, distancias y pagos de repartidores sin depender de hojas manuales frágiles. |
| Solución | Aplicación Django con dashboard HTMX y bot de Telegram para registrar jornadas, proyectar pagos y verificar nóminas. |
| Arquitectura | Monolito Django por capas: `core` concentra reglas de negocio, `dashboard` presenta UI, `bot` adapta comandos y `config` orquesta runtime. |
| Calidad | Gates actuales: Ruff check, Ruff format check, Django checks/migrations cuando aplican y pytest con cobertura mínima del 80%. |
| Revisión en 5 minutos | Leer esta sección, revisar `nomina/core/services`, abrir `docs/quality-roadmap.md` y ejecutar `python scripts/verify_local.py` si Docker está disponible. |

Snapshot verificado con `python scripts/verify_local.py`: **506 passed**, **2 skipped** y **91,00% de cobertura**.

## Docs principales

- [`docs/dashboard-architecture.md`](docs/dashboard-architecture.md) – arquitectura Django/HTMX del dashboard.
- [`docs/quality-roadmap.md`](docs/quality-roadmap.md) – gates de calidad, cobertura y próximos cortes de mejora.

## Stack

| Capa | Herramientas |
|------|--------------|
| Dashboard | Django, HTMX, Tailwind CSS |
| Bot | python-telegram-bot v22 + Django Webhook |
| Background jobs | Celery + Redis |
| Persistencia | PostgreSQL 15, Django ORM |
| Observabilidad | structlog + Sentry opcional |
| Tests | pytest, pytest-django, DB PostgreSQL aislada |
| Infra local | Docker Compose |

## Observabilidad

La aplicación usa `structlog` para emitir logs estructurados y puede enviar errores a Sentry cuando se configura un DSN.

- En desarrollo (`DJANGO_DEBUG=True`), los logs se muestran en formato legible para consola.
- En producción (`DJANGO_DEBUG=False`), los logs se emiten como JSON para facilitar agregación y búsqueda.
- El contexto operativo se agrega automáticamente cuando existe: `user_id` en requests Django, `telegram_id` en interacciones del bot y `task_id` / `task_name` en tareas Celery.
- Para activar Sentry, definir `SENTRY_DSN` en el entorno. Si está vacío o no existe, Sentry queda deshabilitado sin afectar la ejecución.

## Comandos del bot

| Comando | Descripción |
|---------|-------------|
| `/dia [fecha] <total> <agrupados> [propinas]` | Registrar el día |
| `/distanciasem <fecha> <t1> <t2> <t3>` | Guardar el acumulado semanal de distancia |
| `/objetivos <p1> <p2> <p3> <m1> <m2> <m3>` | Configurar targets del reto semanal |
| `/hoy` | Ver lo registrado hoy |
| `/semana` | Resumen semanal + progreso reto |
| `/mes` | Acumulado del mes |
| `/nomina` | Proyección completa con impuestos y mínimo garantizado |
| `/anticipo` | Proyección del próximo anticipo |
| `/pagofinal` | Proyección del próximo pago de nómina |
| `/cobro <importe> [inicio] [fin]` | Registrar anticipo recibido |
| `/periodo <inicio> <fin>` | Bruto generado en cualquier rango de fechas |
| `/registros` | Ver registros de la semana y el mes |
| `/verificar <simples> <agrupados> <bruto>` | Comparar contra la nómina recibida |
| `/reto <tier> <importe>` | Registrar reto semanal logrado |
| `/ranking <puesto>` | Registrar puesto en ranking del mes |
| `/editar <fecha> <total> <agrupados> [propinas] [t1] [t2] [t3]` | Corregir un día |
| `/borrar <fecha> [confirmar]` | Eliminar un registro diario |
| `/ayuda` | Lista de comandos |

## Flujo operativo recomendado

### Cada día trabajado

1. Cargar el día desde el dashboard o con `/dia`.
2. Si FLiiTS muestra distancia acumulada semanal, cargarla con `/distanciasem` o corregir el registro desde dashboard.
3. Revisar la sección Semana para confirmar pedidos entregados, pedidos efectivos para reto, distancia acumulada y propinas.

### Cada semana

1. Configurar objetivos semanales cuando cambien con `/objetivos` o desde dashboard.
2. Revisar si el reto semanal se calcula desde objetivos o desde un bono confirmado.
3. Si el pago real confirma otro valor, registrar el bono/reto manualmente.

### Cuando llega un anticipo

1. Registrar el cobro con `/cobro` o desde la sección de carga del dashboard.
2. Usar `fecha_cobro` como fuente de verdad: el dashboard solo descuenta anticipos ya pagados hasta la fecha actual.
3. Verificar que el período del anticipo coincida con el calendario de pagos de FLiiTS.

### Al cierre mensual

1. Revisar la sección Mes: bruto, retos, vehículo, ajuste mínimo, retenciones, anticipos ya pagados y neto estimado.
2. Registrar ranking mensual si corresponde.
3. Usar `/verificar` o la verificación del dashboard para comparar nómina esperada contra nómina recibida.
4. Cuando el período esté revisado o pagado, cerrarlo desde dashboard para evitar ediciones accidentales.

### Regla mental

La app separa dos conceptos: **generado** no siempre significa **pagado**. Semana y mes muestran producción acumulada; anticipos y nómina dependen del calendario real de pagos.

## Reglas de cálculo que no se negocian

### Tarifas base

| Concepto | Valor |
|----------|-------|
| Pedido simple | 2,35 € |
| Pedido agrupado | 3,52 € |

### Distancia semanal

| Tier | Rango | Bonus |
|------|-------|-------|
| T1 | 5,5 – 7,5 km | +1,00 € / pedido |
| T2 | 7,5 – 13,7 km | +2,00 € / pedido |
| T3 | > 13,7 km | +3,00 € / pedido |

FLiiTS informa la distancia como **acumulado semanal**, no como delta diario. Para semana, quincena, mes e historial se usa el **último acumulado registrado de cada semana**. Esto evita doble conteo.

### Pagos

- Retenciones: **11,48 %** sobre `bruto - vehículo - propinas`.
- Mínimo garantizado 37h: **1.400,88 €/mes**, proporcional a días trabajados.
- Pagos FLiiTS bisemanales según el calendario real de `nomina.core.payment_calendar`.

### Dashboard overview

El overview usa estrictamente el calendario de pagos para períodos, anticipos y pagos. Cero fechas mágicas o hardcodeadas.

## Estructura del proyecto

```text
nomina-bot/
├── nomina/                      # Proyecto Django vigente
│   ├── config/                  # Settings, URLs, Celery
│   ├── core/                    # Modelos Django, servicios de dominio y payment_calendar
│   ├── bot/                     # Adaptador webhook/Celery, handlers
│   ├── dashboard/               # Views/forms Django del dashboard
│   └── templates/               # UI HTMX + Tailwind
├── docs/
├── tests/                       # Suite de tests pytest
├── docker-compose.yml
├── Dockerfile
└── .env.example
```

## Desarrollo local

```bash
# 1. Copiar variables de entorno
cp .env.example .env

# 2. Levantar servicios
docker compose up --build

# 3. Aplicar migraciones
docker compose exec app python nomina/manage.py migrate

# 4. Abrir dashboard Django
# http://localhost:8001/dashboard/
```

## Base de Datos y Verificación de Tests

### Entorno de Tests
Por defecto, la suite de pruebas corre de manera ultra rápida sobre una base de datos **SQLite en memoria** (`:memory:`).

Si querés correr los tests de integración sobre una base de datos **PostgreSQL real** para verificar compatibilidad exacta, podés activarla configurando las siguientes variables de entorno:

- `USE_POSTGRES_TESTS=True` (para forzar el uso de Postgres).
- `TEST_DATABASE_URL` (para indicar la cadena de conexión de pruebas, por ejemplo: `postgresql://user:pass@db:5432/test_nomina_bot`).

> [!IMPORTANT]
> **Salvaguarda de seguridad:** Por diseño, la base de datos indicada para pruebas en `TEST_DATABASE_URL` (o resuelta por default) **debe comenzar obligatoriamente con el prefijo `test_`** para evitar la sobreescritura accidental de la base de datos de desarrollo o producción. Si no cumple esta regla, el sistema levantará una excepción `ImproperlyConfigured` al iniciar.

```bash
# Correr tests localmente (por defecto usa SQLite)
python -m pytest -v

# Correr tests sobre PostgreSQL real (requiere base de datos levantada)
# USE_POSTGRES_TESTS=True TEST_DATABASE_URL=postgresql://user:pass@db:5432/test_nomina_bot python -m pytest -v
```

## Copias de Seguridad y Resiliencia (Backups)

### Generación de Backups
Contamos con un script de backup automatizado en `scripts/backup.sh` diseñado para correr en el host (local o productivo) y interactuar con la base de datos PostgreSQL en contenedor:

1. Lee las credenciales y nombre de base de datos desde el archivo `.env`.
2. Ejecuta `pg_dump` de forma segura dentro del contenedor de la base de datos.
3. Almacena los volcados localmente en el host dentro de la carpeta `backups/` con un timestamp (`backup_YYYYMMDD_HHMMSS.sql`).
4. **Rotación automática:** Elimina automáticamente todas las copias de seguridad de la carpeta `backups/` que tengan más de **7 días de antigüedad** para conservar espacio.

Para correr un backup manualmente:
```bash
bash scripts/backup.sh
```

### Simulacro de Restauración (Restore Drill)
Para restaurar una copia de seguridad en un contenedor Postgres limpio o existente, ejecutá los siguientes pasos detallados en [docs/database_restore_drill.md](docs/database_restore_drill.md):

1. Levantá el servicio de base de datos: `docker compose up -d db`
2. Si la base de datos existente tiene conexiones activas, detené los servicios de la app para liberar bloqueos.
3. Restaurá el archivo de volcado `.sql` (por ejemplo, `backups/backup_20260611_233000.sql`) ejecutando en la terminal del host:
   ```bash
   docker compose exec -T db psql -U <usuario> -d <nombre_db> < backups/backup_YYYYMMDD_HHMMSS.sql
   ```

## Quality gates

Antes de pushear, corré los mismos controles que usa CI:

```bash
python -m ruff check .
python -m ruff format --check .
python nomina/manage.py check
python nomina/manage.py makemigrations --check --dry-run
python -m pytest -v --cov=nomina --cov-report=term-missing --cov-fail-under=80
```

> Nota de verificación: `python scripts/verify_local.py` agrupa los checks locales. Algunas comprobaciones de runtime requieren Docker, Redis y Celery activos; si esos servicios no están levantados, pueden quedar bloqueadas por entorno aunque los gates de lint, formato, Django y pytest pasen.

Test layout:

- `tests/core/` → services, payroll math, models, calendar, payment projections.
- `tests/bot/` → Telegram handlers, webhook, Celery dispatch.
- `tests/dashboard/` → HTMX dashboard views, forms, templates, overview summaries.
- `tests/config/` → settings, CI/compose, setup validation.
- `tests/cleanup/` → legacy-runtime removal contracts.

El umbral actual de cobertura es **80%**. Snapshot reciente con `python scripts/verify_local.py`: **506 passed**, **2 skipped** y **91,00% de cobertura**.

## CI con GitHub Actions

La pipeline de GitHub Actions ejecuta los mismos gates base:

```bash
ruff check .
ruff format --check .
pytest --cov=nomina --cov-report=term-missing --cov-fail-under=80
```

El reporte de cobertura se publica en el resumen del job de GitHub Actions.

## Variables de entorno

| Variable | Descripción |
|----------|-------------|
| `TELEGRAM_BOT_TOKEN` * | Token del bot |
| `DATABASE_URL` * | PostgreSQL sync URL (`postgresql://...`) |
| `SECRET_TOKEN` * | Token de validación de webhook |
| `WEBHOOK_URL` | URL pública en producción |
| `DJANGO_SECRET_KEY` * | Secret key Django |
| `DJANGO_DEBUG` | Debug Django |
| `DJANGO_ALLOWED_HOSTS` | Hosts permitidos Django |
| `CELERY_BROKER_URL` | Redis broker Celery |
| `CELERY_RESULT_BACKEND` | Redis backend Celery |
| `SENTRY_DSN` | DSN opcional para activar captura de errores en Sentry |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Configuración Docker PostgreSQL |
| `USE_POSTGRES_TESTS` | Booleano para forzar el uso de PostgreSQL en los tests |
| `TEST_DATABASE_URL` | URL de conexión de la base de datos de pruebas (debe empezar con `test_`) |
