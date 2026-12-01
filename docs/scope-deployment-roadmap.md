# Project scope, deployment path, and roadmap

`nomina-bot` is now a **production-shaped personal MVP**: strong payroll rules, a Django/HTMX dashboard, a natively integrated Telegram bot, and PostgreSQL-backed tests. It is not yet a generic multiuser payroll product.

## Current scope

| Area | Current responsibility |
|------|------------------------|
| Django dashboard | Primary UI at `/dashboard/`, rendered with Django templates, HTMX partials, and Tailwind CSS. |
| Telegram bot / services | Business logic living in `nomina.core.services` and Telegram handlers natively wired in Django via Celery. |
| Shared PostgreSQL DB | Single source of truth for bot, dashboard, audit records, and tests. |
| Celery / Redis | Async Telegram update processing path for webhook delivery. |
| Audit trail | Saved payroll verification snapshots for later reconciliation. |

## What is ready now

| Status | Area |
|--------|------|
| Ready | Core payroll calculations: daily, weekly, period, monthly, anticipo, final pay |
| Ready | Django/HTMX/Tailwind dashboard as the primary dashboard surface |
| Ready | Telegram bot command set running 100% on Django services |
| Ready | PostgreSQL persistence and Django ORM migrations |
| Ready | DB-backed pytest suite: isolated native transactions via `pytest-django` |
| Ready | Overview calculations aligned with real `PAYMENT_CALENDAR` periods |
| Ready | Full deprecation of FastAPI, SQLAlchemy, Alembic, and Streamlit |

## What is intentionally not ready yet

- No complete multiuser product model.
- Django staff access is not a full per-rider authorization system.
- The product rules remain FLiiTS/rider-specific.
- Backup, restore, monitoring, and incident playbooks still need production hardening.

## Deployment path

1. Provision a host with HTTPS and a public URL.
2. Run PostgreSQL with persistent storage or a managed database.
3. Configure env vars for Django, PostgreSQL, Telegram, Celery/Redis, and webhook secrets.
4. Apply Django migrations before opening traffic (`python manage.py migrate`).
5. Start Django (`manage.py runserver` or Gunicorn) for the dashboard and webhook reception.
6. Start Celery worker (`celery -A nomina.config worker`) for background processing.
7. Verify `/health/`, Telegram webhook delivery, Celery worker health, and `/dashboard/`.
8. Run the DB-backed pytest gate against a separate test database before release.

## Operational requirements

| Requirement | Why it matters |
|-------------|----------------|
| Public HTTPS endpoint | Telegram requires a reachable secure webhook in production. |
| Secret token validation | Prevents unauthenticated webhook calls. |
| Persistent PostgreSQL | Payroll/audit data is the product. Losing it is unacceptable. |
| Redis + Celery supervision | Required to offload webhook processing so Telegram doesn't timeout. |
| Backup and restore plan | Required before treating it as production data. |
| Test DB separation | `pytest-django` manages DB setup; never point tests at production. |

## Decision framing

| Frame | Meaning | Recommended now |
|------|---------|------------------|
| Personal MVP | One operator avoids spreadsheet drift with real payroll data. | **Yes** |
| Portfolio project | Demonstrates TDD, clean architecture, and Django mastery. | **Yes** |
| Multiuser SaaS | Multiple riders, roles, onboarding, and secure tenant boundaries. | **Not yet** |

## Recommended roadmap

### Next technical slices

- Harden deployment: reverse proxy (Nginx), backups, restart strategy, and monitoring.
- Add proper auth if more than one rider/operator will use it.
- Implement production-ready static file serving (e.g., WhiteNoise).

### Next product slices

- Clarify who can enter, edit, and verify payroll data.
- Define the smallest useful review workflow for payroll verification.
- Decide whether the dashboard remains an internal operator tool or becomes a shared product surface.

## Bottom line

The project is a **100% pure Django application**, backed by real PostgreSQL tests and real FLiiTS payment-calendar semantics.
