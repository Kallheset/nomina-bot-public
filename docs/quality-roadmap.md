# Quality Roadmap

This roadmap defines the quality work required before adding more product features. Each step has a concrete verification gate so progress can be checked instead of assumed.

## Current baseline

| Area | Current state |
|------|---------------|
| Runtime stack | Django-only runtime after removing legacy FastAPI, Streamlit, SQLAlchemy, and Alembic paths. |
| Test command | `python -m pytest -v` |
| CI | GitHub Actions runs pytest with deterministic Django test settings. |
| Branch state | Must be checked before each delivery; do not push while behind remote without syncing first. |
| OpenSpec | `django-final-migration` is recorded; obsolete FastAPI context was removed. |

## Review order

1. Stabilize repository state.
2. Add automated quality gates.
3. Tighten architecture boundaries.
4. Improve test structure and coverage.
5. Add operational checks.
6. Resume dashboard/product improvements.

## Phase 0 - Repository hygiene

Goal: make sure we are working from a clean, reviewable base.

### Tasks

- [x] Resolve local branch drift against `origin/master`.
- [x] Decide whether `openspec/specs/dashboard-weekly-progress/spec.md` is active backlog or should be removed. Kept as active backlog.
- [x] Ensure `git status --short` is clean except intentional work in progress.
- [x] Re-run the full test suite after sync.

### Verification

```bash
git status --short --branch
python -m pytest -v
```

### Done when

- [x] Branch is synchronized or the divergence plan is documented.
- [x] Working tree contains only intentional changes.
- [x] Full pytest suite passes.

## Phase 1 - Quality gates in CI

Goal: prevent broken style, formatting, and tests from reaching the main branch.

### Tasks

- [x] Add `ruff` for linting.
- [x] Add `ruff format --check` or equivalent formatting check.
- [x] Split GitHub Actions into clear steps: install, lint, tests.
- [x] Document local quality commands in `README.md`.

### Verification

```bash
ruff check .
ruff format --check .
python -m pytest -v
```

### Done when

- [x] CI fails on lint errors.
- [x] CI fails on formatting drift.
- [x] CI still runs the full pytest suite.
- [x] README shows the exact commands developers should run locally.

## Phase 2 - Coverage visibility

Goal: make test confidence measurable without pretending coverage is the same as quality.

### Tasks

- [x] Add `pytest-cov` to test tooling.
- [x] Generate terminal coverage report for `nomina/`.
- [x] Set the current minimum threshold: 80%.
- [x] Identify the lowest-covered modules before writing new product code.

### Verification

```bash
python -m pytest --cov=nomina --cov-report=term-missing --cov-fail-under=80
```

### Done when

- [x] Coverage is visible in local runs and CI.
- [x] Coverage threshold is documented.
- [x] Low-coverage risk areas are listed before feature work continues.

### Current baseline

- Verified snapshot: 506 passed, 2 skipped, 91.00% coverage.
- Minimum threshold: 80%.
- Current lower-covered production modules:
  - `nomina.core.admin` - 70%.
  - `nomina.core.middleware` - 71%.
  - `nomina.bot.application` - 72%.
  - `nomina.config.settings` - 72%.
  - `nomina.bot.observability` - 74%.
  - `nomina.bot.persistence` - 75%.
  - Django entrypoints `asgi.py`, `wsgi.py`, and `manage.py` are low-value for
    behavior coverage and should not drive feature work priorities.

## Phase 3 - Architecture boundary review

Goal: keep business rules in `nomina/core`, and delivery concerns in `bot` or `dashboard`.

### Target boundaries

| Layer | Responsibility | Must not do |
|-------|----------------|-------------|
| `nomina/core` | Domain calculations, Django ORM services, payroll rules. | Telegram or template rendering. |
| `nomina/bot` | Telegram command parsing and replies. | Own payroll calculations. |
| `nomina/dashboard` | Django views, forms, templates, HTMX responses. | Duplicate core business rules. |
| `nomina/config` | Settings, URLs, Celery, and runtime configuration. | Domain behavior. |

### Tasks

- [x] Scan `nomina/bot` for duplicated calculation logic.
- [x] Scan `nomina/dashboard` for duplicated payroll rules.
- [x] Move duplicated business logic into `nomina/core/services`.
- [x] Add tests around any moved behavior before refactoring.

### Verification

```bash
python -m pytest -v
```

Manual review checklist:

- [x] Bot handlers delegate DB/business work to core services.
- [x] Dashboard views delegate DB/business work to core services.
- [x] Core services do not import bot or dashboard modules.

### Current boundary audit

- Centralized aggregate payroll totals in `nomina.core.services.summarize_payroll_records`.
- Removed direct tariff arithmetic from bot message rendering and dashboard summary builders.
- Fixed period summary distance handling so distance bonus is not counted twice.
- Verified `nomina/core` has no imports from `nomina.bot` or `nomina.dashboard`.

## Phase 4 - Test structure cleanup

Goal: make tests easier to maintain and safer to extend.

### Tasks

- [x] Group tests by layer: core services, bot handlers, dashboard views/templates, config/CI.
- [x] Introduce reusable factories or fixtures for `User` and `DailyRecord`; weekly targets and bonuses remain explicit where test readability benefits.
- [x] Remove tests that assert implementation details instead of behavior. No removal was needed in this pass; migration contract tests remain intentionally structural.
- [x] Keep regression tests for payroll math and payment calendar behavior.

### Verification

```bash
python -m pytest -v
```

### Done when

- [x] New tests can be written without copy-pasting large setup blocks.
- [x] Test names describe behavior, not implementation internals.
- [x] Payroll-critical tests remain explicit and readable.

### Current test layout

- `tests/core/` - domain services, payroll math, models, calendar, payment projections.
- `tests/bot/` - Telegram handlers, webhook, Celery dispatch.
- `tests/dashboard/` - HTMX dashboard views, forms, templates, overview summaries.
- `tests/config/` - Django settings, CI/compose, setup validation.
- `tests/cleanup/` - legacy-runtime removal contracts.
- Shared setup lives in `tests/conftest.py` with `user_factory` and `daily_record_factory`.

## Phase 5 - Operational readiness

Goal: make the app easier to run, debug, and operate locally.

### Tasks

- [x] Add or verify a Django healthcheck endpoint.
- [x] Add a Celery worker smoke check.
- [x] Review `.env.example` against current Django-only runtime.
- [x] Document local run commands for web, bot, worker, migrations, and tests.
- [x] Review logging configuration for useful production diagnostics.

### Verification

```bash
python nomina/manage.py check
python nomina/manage.py migrate --check
python -m pytest -v
```

### Done when

- [x] A developer can boot the project from README without guessing.
- [x] CI catches missing settings or broken migrations.
- [x] Runtime failures have useful logs.

## Phase 6 - Product improvements after quality gates

Goal: improve user-facing value only after the base is stable.

### Candidate work

- [ ] Clarify weekly generated earnings versus bi-weekly payout.
- [ ] Improve mobile data-entry flow.
- [ ] Improve dashboard payment calendar visibility.
- [ ] Add dashboard progress/target UX only if the spec is still valid.

### Entry criteria

- [ ] Phase 0 is complete.
- [ ] Phase 1 quality gates are active in CI.
- [ ] Full test suite passes.

## Definition of quality for this project

A change is not considered ready unless:

- [ ] It has a clear work-unit commit.
- [ ] It keeps business rules in `nomina/core`.
- [ ] It includes or updates tests for changed behavior.
- [ ] `python -m pytest -v` passes.
- [ ] CI quality gates pass.
- [ ] Documentation is updated when workflow or runtime behavior changes.

## Verification note

Some runtime checks require Docker, Redis, and Celery to be running. If those services are unavailable, document the environment block separately from lint, format, Django, and pytest results.
