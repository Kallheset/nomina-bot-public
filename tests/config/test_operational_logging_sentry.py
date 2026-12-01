from __future__ import annotations

from unittest.mock import Mock

import structlog


def _renderer_class_name(processors: list[object]) -> str:
    return processors[-1].__class__.__name__


def test_configure_logging_uses_console_renderer_for_debug() -> None:
    from nomina.config.logging import configure_logging

    logging_config = configure_logging(debug=True)
    processors = structlog.get_config()["processors"]

    assert _renderer_class_name(processors) == "ConsoleRenderer"
    assert logging_config["formatters"]["structlog"]["()"].__module__ == (
        "structlog.stdlib"
    )
    assert logging_config["handlers"]["console"]["formatter"] == "structlog"


def test_configure_logging_uses_json_renderer_for_production() -> None:
    from nomina.config.logging import configure_logging

    logging_config = configure_logging(debug=False)
    processors = structlog.get_config()["processors"]

    assert _renderer_class_name(processors) == "JSONRenderer"
    assert logging_config["root"] == {"handlers": ["console"], "level": "INFO"}


def test_redact_sensitive_data_recursively_sanitizes_credentials() -> None:
    from nomina.config.logging import redact_sensitive_data

    payload = {
        "username": "operator",
        "password": "plain-text",
        "nested": {
            "authorization": "Bearer secret-token",
            "notes": [
                {"token": "abc123"},
                {"safe": "keep-me"},
            ],
        },
    }

    assert redact_sensitive_data(payload) == {
        "username": "operator",
        "password": "[REDACTED]",
        "nested": {
            "authorization": "[REDACTED]",
            "notes": [
                {"token": "[REDACTED]"},
                {"safe": "keep-me"},
            ],
        },
    }


def test_configure_sentry_skips_initialization_without_dsn(monkeypatch) -> None:
    from nomina.config import logging as observability_logging

    init = Mock()
    monkeypatch.setattr(observability_logging.sentry_sdk, "init", init)

    observability_logging.configure_sentry(dsn="", debug=True)

    init.assert_not_called()


def test_configure_sentry_initializes_django_and_celery_integrations(
    monkeypatch,
) -> None:
    from nomina.config import logging as observability_logging

    init = Mock()
    monkeypatch.setattr(observability_logging.sentry_sdk, "init", init)

    observability_logging.configure_sentry(
        dsn="https://public@sentry.example/1", debug=False
    )

    init.assert_called_once()
    kwargs = init.call_args.kwargs
    assert kwargs["dsn"] == "https://public@sentry.example/1"
    assert kwargs["send_default_pii"] is False
    assert kwargs["debug"] is False
    assert {
        integration.__class__.__name__ for integration in kwargs["integrations"]
    } == {
        "DjangoIntegration",
        "CeleryIntegration",
    }
    assert callable(kwargs["before_send"])


def test_settings_exposes_sentry_dsn_and_structlog_configuration(settings) -> None:
    assert hasattr(settings, "SENTRY_DSN")
    assert settings.LOGGING["formatters"]["structlog"]["()"].__module__ == (
        "structlog.stdlib"
    )
    assert settings.LOGGING["loggers"]["nomina.audit"]["propagate"] is True
