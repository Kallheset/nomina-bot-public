import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, override_settings
from django.urls import resolve


def _json_payload(response):
    return json.loads(response.content.decode("utf-8"))


def test_health_url_resolves_to_core_healthcheck_view():
    match = resolve("/health/")

    assert match.url_name == "health"
    assert match.func.__module__ == "nomina.core.views"
    assert match.func.__name__ == "healthcheck"


@override_settings(CELERY_BROKER_URL="redis://redis:6379/0")
def test_healthcheck_returns_ok_when_database_and_redis_are_available():
    from nomina.core.views import healthcheck

    cursor = MagicMock()
    cursor.__enter__.return_value = cursor
    redis_client = MagicMock()
    redis_client.ping.return_value = True
    request = RequestFactory().get("/health/")

    with (
        patch("nomina.core.views.connections") as connections,
        patch(
            "nomina.core.views.redis.Redis.from_url", return_value=redis_client
        ) as redis_from_url,
    ):
        connections.__getitem__.return_value.cursor.return_value = cursor
        response = healthcheck(request)

    assert response.status_code == 200
    assert _json_payload(response) == {
        "status": "ok",
        "checks": {
            "database": {"status": "ok"},
            "redis": {"status": "ok"},
        },
    }
    cursor.execute.assert_called_once_with("SELECT 1")
    redis_from_url.assert_called_once_with("redis://redis:6379/0")
    redis_client.ping.assert_called_once_with()


def test_healthcheck_returns_degraded_when_database_is_unavailable():
    from nomina.core.views import healthcheck

    redis_client = MagicMock()
    redis_client.ping.return_value = True
    request = RequestFactory().get("/health/")

    with (
        patch("nomina.core.views.connections") as connections,
        patch("nomina.core.views.redis.Redis.from_url", return_value=redis_client),
    ):
        connections.__getitem__.return_value.cursor.side_effect = RuntimeError(
            "db down"
        )
        response = healthcheck(request)

    assert response.status_code == 503
    assert _json_payload(response) == {
        "status": "degraded",
        "checks": {
            "database": {"status": "error"},
            "redis": {"status": "ok"},
        },
    }


def test_healthcheck_returns_degraded_when_redis_is_unavailable():
    from nomina.core.views import healthcheck

    cursor = MagicMock()
    cursor.__enter__.return_value = cursor
    redis_client = MagicMock()
    redis_client.ping.side_effect = RuntimeError("redis down")
    request = RequestFactory().get("/health/")

    with (
        patch("nomina.core.views.connections") as connections,
        patch("nomina.core.views.redis.Redis.from_url", return_value=redis_client),
    ):
        connections.__getitem__.return_value.cursor.return_value = cursor
        response = healthcheck(request)

    assert response.status_code == 503
    assert _json_payload(response) == {
        "status": "degraded",
        "checks": {
            "database": {"status": "ok"},
            "redis": {"status": "error"},
        },
    }


def test_logging_configuration_writes_structured_logs_to_stdout(settings):
    logging_config = settings.LOGGING

    assert logging_config["formatters"]["structlog"]["()"].__module__ == (
        "structlog.stdlib"
    )
    assert logging_config["handlers"]["console"] == {
        "class": "logging.StreamHandler",
        "formatter": "structlog",
        "stream": "ext://sys.stdout",
    }
    assert logging_config["root"] == {"handlers": ["console"], "level": "INFO"}
    for logger_name in ["django", "celery", "nomina"]:
        assert logging_config["loggers"][logger_name] == {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        }
    assert logging_config["loggers"]["nomina.audit"] == {
        "handlers": ["console"],
        "level": "INFO",
        "propagate": True,
    }


def test_env_example_documents_django_celery_stack_without_legacy_references():
    env_example = Path(__file__).resolve().parents[2] / ".env.example"
    content = env_example.read_text(encoding="utf-8")

    assert "DJANGO_SECRET_KEY=" in content
    assert "DATABASE_URL=postgresql://" in content
    assert "CELERY_BROKER_URL=redis://" in content
    assert "CELERY_RESULT_BACKEND=redis://" in content
    for legacy_reference in [
        "FastAPI",
        "Alembic",
        "Uvicorn",
        "asyncpg",
        "DASHBOARD_API_URL",
    ]:
        assert legacy_reference not in content
