import os
import json
import subprocess
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import django
from django.db import models
from django.test import RequestFactory, override_settings


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")
django.setup()


def _staff_request(path: str, *, query: dict[str, object] | None = None):
    request = RequestFactory().get(path, data=query or {}, HTTP_HX_REQUEST="true")
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)
    return request


def test_django_settings_runtime_contract_matches_migration_design():
    from django.conf import settings

    template_dir = Path(settings.BASE_DIR) / "nomina" / "templates"

    # The rider works in Spain: "today" (screenshots, /hoy) must be Spain's day.
    assert settings.TIME_ZONE == "Europe/Madrid"
    # Beat schedules (17:35 sync, Monday 10:00 reports) run on Spain's clock too.
    assert settings.CELERY_TIMEZONE == "Europe/Madrid"
    assert settings.LANGUAGE_CODE == "es-ar"
    assert settings.ROOT_URLCONF == "nomina.config.urls"
    assert settings.TEMPLATES[0]["DIRS"] == [template_dir]
    assert settings.SECRET_TOKEN == "test-secret"
    assert settings.CELERY_BROKER_URL == "redis://redis:6379/0"
    assert settings.CELERY_RESULT_BACKEND == "redis://redis:6379/0"


def test_django_security_settings_enable_hsts_only_outside_debug():
    environment = os.environ.copy()
    environment.update(
        {
            "DJANGO_SETTINGS_MODULE": "nomina.config.settings",
            "DJANGO_DEBUG": "false",
            "DJANGO_SECRET_KEY": "production-test-secret-key",
            "DATABASE_URL": "sqlite:///production-test.sqlite3",
        }
    )
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from django.conf import settings; "
                "print(settings.SECURE_HSTS_SECONDS, "
                "settings.SECURE_HSTS_INCLUDE_SUBDOMAINS, "
                "settings.SECURE_HSTS_PRELOAD)"
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert completed.stdout.strip() == "3600 False False"


def _settings_process(environment_overrides: dict[str, str | None]):
    environment = os.environ.copy()
    environment.update(
        {
            "DJANGO_SETTINGS_MODULE": "nomina.config.settings",
            "DJANGO_DEBUG": "false",
            "DJANGO_SECRET_KEY": "production-test-secret-key",
            "DATABASE_URL": "sqlite:///production-test.sqlite3",
            "SECRET_TOKEN": "",
            "TELEGRAM_BOT_TOKEN": "",
            "WEBHOOK_URL": "",
        }
    )
    for name, value in environment_overrides.items():
        if value is None:
            environment.pop(name, None)
        else:
            environment[name] = value
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "from django.conf import settings; print('loaded', settings.DEBUG)",
        ],
        capture_output=True,
        text=True,
        env=environment,
    )


def test_production_dashboard_only_allows_empty_telegram_secret():
    completed = _settings_process({})
    assert completed.returncode == 0
    assert completed.stdout.strip() == "loaded False"


def test_production_requires_a_non_empty_independent_django_secret_key():
    completed = _settings_process(
        {
            "DJANGO_SECRET_KEY": "",
            "SECRET_TOKEN": "telegram-webhook-secret",
        }
    )

    assert completed.returncode != 0
    assert "DJANGO_SECRET_KEY is required" in completed.stderr


def test_production_rejects_a_whitespace_only_django_secret_key():
    completed = _settings_process({"DJANGO_SECRET_KEY": "   "})

    assert completed.returncode != 0
    assert "DJANGO_SECRET_KEY is required" in completed.stderr


def test_production_rejects_a_django_key_that_matches_the_telegram_secret():
    completed = _settings_process(
        {
            "DJANGO_SECRET_KEY": "shared-secret",
            "SECRET_TOKEN": "shared-secret",
        }
    )

    assert completed.returncode != 0
    assert "must not match SECRET_TOKEN" in completed.stderr


def test_production_requires_django_secret_key_when_only_telegram_secret_is_set():
    completed = _settings_process(
        {
            "DJANGO_SECRET_KEY": None,
            "SECRET_TOKEN": "telegram-webhook-secret",
        }
    )

    assert completed.returncode != 0
    assert "DJANGO_SECRET_KEY" in completed.stderr


def test_production_does_not_use_telegram_secret_as_django_secret_key():
    completed = _settings_process(
        {
            "DJANGO_SECRET_KEY": "",
            "SECRET_TOKEN": "telegram-webhook-secret",
            "TELEGRAM_BOT_TOKEN": "configured",
        }
    )

    assert completed.returncode != 0
    assert "DJANGO_SECRET_KEY is required" in completed.stderr


def test_production_telegram_configuration_requires_webhook_secret():
    completed = _settings_process({"TELEGRAM_BOT_TOKEN": "configured"})
    assert completed.returncode != 0
    assert "SECRET_TOKEN is required" in completed.stderr


def test_debug_fully_disables_env_configured_hsts():
    environment = os.environ.copy()
    environment.update(
        {
            "DJANGO_SETTINGS_MODULE": "nomina.config.settings",
            "DJANGO_DEBUG": "true",
            "DJANGO_SECURE_HSTS_SECONDS": "86400",
            "DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS": "true",
            "DJANGO_SECURE_HSTS_PRELOAD": "true",
        }
    )
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from django.conf import settings; "
                "print(settings.SECURE_HSTS_SECONDS, settings.SECURE_HSTS_INCLUDE_SUBDOMAINS, settings.SECURE_HSTS_PRELOAD)"
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert completed.stdout.strip() == "0 False False"


def test_core_model_relationships_are_cascading_schema_parity_contracts():
    from nomina.core.models import DailyRecord, NominaRecord, NominaRecordLine, User

    daily_user = DailyRecord._meta.get_field("user")
    nomina_user = NominaRecord._meta.get_field("user")
    nomina_record = NominaRecordLine._meta.get_field("nomina_record")

    assert daily_user.remote_field.model is User
    assert daily_user.remote_field.on_delete is models.CASCADE
    assert daily_user.remote_field.related_name == "daily_records"
    assert nomina_user.remote_field.model is User
    assert nomina_user.remote_field.on_delete is models.CASCADE
    assert nomina_user.remote_field.related_name == "nomina_records"
    assert nomina_record.remote_field.model is NominaRecord
    assert nomina_record.remote_field.on_delete is models.CASCADE
    assert nomina_record.remote_field.related_name == "lines"


@override_settings(SECRET_TOKEN="expected-secret")
def test_telegram_webhook_rejects_malformed_json_without_enqueueing():
    from nomina.bot.views import telegram_webhook

    request = RequestFactory().post(
        "/webhook/telegram/",
        data=b"{not valid json",
        content_type="application/json",
        HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="expected-secret",
    )

    with patch("nomina.bot.views.process_telegram_update.delay") as enqueue:
        response = telegram_webhook(request)

    assert response.status_code == 400
    assert response.content == b"Invalid Telegram update payload"
    enqueue.assert_not_called()


def test_dashboard_htmx_e2e_smoke_renders_page_and_overview_interaction():
    from nomina.dashboard.views import dashboard_page, overview_partial

    from nomina.dashboard.summaries import (
        DashboardUser,
        ExecutiveOverview,
        OverviewAlert,
        OverviewMetric,
    )

    user = DashboardUser(id=7, username="ana", telegram_id=12345)
    overview = ExecutiveOverview(
        metrics=(OverviewMetric("Neto", "123,45 €", "Mes actual"),),
        alerts=(OverviewAlert("success", "Sin pendientes", "Todo cargado"),),
    )

    with (
        patch("nomina.dashboard.views.list_users", return_value=(user,)),
        patch(
            "nomina.dashboard.views.get_user_executive_overview", return_value=overview
        ),
    ):
        page_response = dashboard_page(_staff_request("/dashboard/"))

    with patch(
        "nomina.dashboard.views.get_user_executive_overview", return_value=overview
    ) as service:
        partial_response = overview_partial(
            _staff_request(
                "/dashboard/partials/overview/",
                query={
                    "user_id": 7,
                    "year": 2026,
                    "month": 5,
                    "selected_date": "2026-05-01",
                },
            )
        )

    page_html = page_response.content.decode()
    partial_html = partial_response.content.decode()
    assert page_response.status_code == 200
    assert "Nómina Dashboard" in page_html
    assert 'hx-get="/dashboard/partials/overview/"' in page_html
    assert 'value="7" selected' in page_html
    assert partial_response.status_code == 200
    assert "Resumen rápido" in partial_html
    assert "Neto" in partial_html
    assert "123,45 €" in partial_html
    assert "Sin pendientes" in partial_html
    assert service.call_args.kwargs == {
        "user_id": 7,
        "year": 2026,
        "month": 5,
        "reference_date": date(2026, 5, 1),
    }


def test_dashboard_htmx_e2e_smoke_rejects_invalid_partial_interaction():
    from nomina.dashboard.views import weekly_partial

    request = _staff_request(
        "/dashboard/partials/weekly/", query={"user_id": 7, "week_start": "not-a-date"}
    )

    with patch("nomina.dashboard.views.get_user_weekly_summary") as service:
        response = weekly_partial(request)

    assert response.status_code == 400
    assert response.content == b"Invalid dashboard query parameter"
    service.assert_not_called()


def test_telegram_webhook_processing_e2e_smoke_acknowledges_and_dispatches_payload():
    from nomina.bot.views import telegram_webhook

    payload = {
        "update_id": 2001,
        "message": {
            "message_id": 5,
            "date": 1716230400,
            "chat": {"id": 42, "type": "private"},
            "from": {"id": 42, "is_bot": False, "first_name": "Ana"},
            "text": "/start",
        },
    }
    request = RequestFactory().post(
        "/webhook/telegram/",
        data=payload,
        content_type="application/json",
        HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="test-secret",
    )

    with patch("nomina.bot.views.process_telegram_update.delay") as enqueue:
        response = telegram_webhook(request)

    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"
    assert json.loads(response.content) == {"ok": True, "queued": True}
    enqueue.assert_called_once_with(payload)


def test_dashboard_verifications_e2e_smoke_renders_saved_processing_result():
    from nomina.dashboard.views import verifications_partial

    verification = SimpleNamespace(
        created_at=datetime(2026, 5, 21, 9, 30),
        periodo_inicio=date(2026, 5, 1),
        periodo_fin=date(2026, 5, 15),
        bruto=Decimal("321.50"),
        dist_t1=1,
        dist_t2=2,
        dist_t3=3,
        propinas=Decimal("12.75"),
    )

    request = _staff_request(
        "/dashboard/partials/verifications/",
        query={"user_id": 7, "month_start": "2026-05-01", "month_end": "2026-05-31"},
    )

    with patch(
        "nomina.dashboard.views.get_user_verification_history",
        return_value=(verification,),
    ) as service:
        response = verifications_partial(request)

    html = response.content.decode()
    assert response.status_code == 200
    assert "Auditor" in html and "n" + chr(38) + "oacute;mina" in html
    assert "01/05" + chr(38) + "ndash;15/05/2026" in html
    assert "321,50 " + chr(38) + "euro;" in html
    assert "12,75 " + chr(38) + "euro;" in html
    assert service.call_args.kwargs == {
        "user_id": 7,
        "month_start": date(2026, 5, 1),
        "month_end": date(2026, 5, 31),
    }
