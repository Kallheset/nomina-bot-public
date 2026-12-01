# Dashboard architecture

The dashboard is built entirely with **Django + HTMX + Tailwind CSS**. Django is the single UI surface and shares the exact same business service layer (`nomina.core.services`) as the Telegram bot.

## Current decision

| Area | Decision |
|------|----------|
| UI framework | Use Django templates with HTMX partial swaps and Tailwind utility classes. |
| Data source | Read from the shared PostgreSQL database through the unified service layer. |
| Business rules | Keep payroll calculations in `nomina.core.services`; templates render returned values only. |
| Architecture | Pure monolithic Django. No legacy APIs, no split stacks. |

## Runtime map

| Layer | Files | Responsibility |
|-------|-------|----------------|
| Django shell | `nomina/templates/pages/dashboard/*.html` | Full dashboard page, sidebar, HTMX target containers. |
| Django partials | `nomina/templates/partials/dashboard/*.html` | Overview, weekly, period, monthly, verification, and data-entry fragments. |
| Django views/forms | `nomina/dashboard/views.py`, `nomina/dashboard/forms.py` | Request parsing, user/date selection, form handling, partial rendering. |
| Django core models | `nomina/core/models.py` | The Single Source of Truth for DB schemas. |
| Shared view models | `nomina/dashboard/summaries.py` | Payroll summaries mapping service outputs for the UI. |
| Business Services | `nomina/core/services.py` | Reusable domain logic strictly separated from HTTP/Views. |
| Payment calendar | `nomina/core/payment_calendar.py` | Real FLiiTS payment periods used by overview and period/month calculations. |

## Data flow

```text
Browser
  -> Django page / HTMX request
  -> nomina.dashboard.views
  -> nomina.core.services / summaries
  -> PostgreSQL
  -> typed summary objects
  -> Django templates + Tailwind markup
```

Templates do not decide payroll rules. They receive already-calculated summaries and render them.

## HTMX boundary

| Interaction | Contract |
|-------------|----------|
| Sidebar navigation | Loads section partials into the dashboard content target. |
| Date/user controls | Preserve selected user and selected date across partial requests. |
| Out-of-band controls | HTMX responses may update controls without replacing the whole shell. |
| Week navigation | Previous/next links move by 7 days and must not submit stale hidden date values. |

## Calculation boundaries

| Rule | Where it is enforced |
|------|----------------------|
| Weekly distance is cumulative | Core services use the latest record per week. |
| Simple orders are derived | Weekly earnings derive `simples = total_pedidos - (agrupados * 2)`. |
| Only achieved weekly bonus counts | `WeeklyBonus.logrado=True` gates bonus inclusion. |
| Weekly target dates normalize to Monday | Django forms normalize `semana_inicio`. |
| Overview payout windows follow real calendar | Overview uses `payment_calendar`; no hardcoded month payout windows. |
| Retentions exclude tips for weekly/period estimates | Retention base remains aligned with service calculations. |

## User selection and auth boundary

- Dashboard queries receive `user_id` explicitly.
- Single-user data can auto-select the only available user.
- Multi-user data requires explicit selection.
- Django staff access is a dashboard gate, not a complete tenant/role authorization model.

## Testing contract

The suite is DB-backed, running via `pytest` and `pytest-django`, ensuring total transaction isolation.

| Capability | Current state |
|------------|---------------|
| DB isolation | `pytest-django` isolates every test natively in a transaction block. |
| Django coverage | Setup, models, admin, HTMX templates, views, forms, webhook/Celery path. |
| Dashboard coverage | Overview, weekly, period, monthly, verification, data entry, error flows. |
| Payment calendar regression | Overview and monthly/period calculations use real calendar semantics. |

Canonical gate:

```bash
python -m pytest -v
```

Focused dashboard gate:

```bash
python -m pytest \
  tests/test_dashboard_overview.py \
  tests/test_dashboard_weekly.py \
  tests/test_dashboard_periods.py \
  tests/test_dashboard_monthly.py \
  tests/test_dashboard_verifications.py \
  -v
```

## Evolution path

1. Keep Django as the dashboard surface.
2. Maintain strict separation between UI forms and `nomina.core.services`.
3. Add real authorization only when the product becomes multiuser.
