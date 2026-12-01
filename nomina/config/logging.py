from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import sentry_sdk
import structlog
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.django import DjangoIntegration


REDACTED_VALUE = "[REDACTED]"
SENSITIVE_KEYS = {
    "access_token",
    "api_key",
    "authorization",
    "body",
    "cookie",
    "cookies",
    "csrfmiddlewaretoken",
    "password",
    "request_body",
    "refresh_token",
    "secret",
    "sessionid",
    "set-cookie",
    "token",
    "x-telegram-bot-api-secret-token",
}


def redact_sensitive_data(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: REDACTED_VALUE
            if _is_sensitive_key(key)
            else redact_sensitive_data(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive_data(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_sensitive_data(item) for item in value)
    return value


def configure_logging(*, debug: bool) -> dict[str, Any]:
    renderer = (
        structlog.dev.ConsoleRenderer(colors=True)
        if debug
        else structlog.processors.JSONRenderer()
    )
    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        _redact_event_dict,
    ]

    structlog.configure(
        processors=[*shared_processors, renderer],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "structlog": {
                "()": structlog.stdlib.ProcessorFormatter,
                "processor": renderer,
                "foreign_pre_chain": shared_processors,
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "structlog",
                "stream": "ext://sys.stdout",
            },
        },
        "root": {
            "handlers": ["console"],
            "level": "INFO",
        },
        "loggers": {
            "django": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False,
            },
            "celery": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False,
            },
            "nomina": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False,
            },
            "nomina.audit": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": True,
            },
            "httpx": {
                "handlers": ["console"],
                "level": "WARNING",
                "propagate": False,
            },
            "httpcore": {
                "handlers": ["console"],
                "level": "WARNING",
                "propagate": False,
            },
        },
    }


def configure_sentry(*, dsn: str, debug: bool) -> None:
    if not dsn:
        return

    sentry_sdk.init(
        dsn=dsn,
        integrations=[DjangoIntegration(), CeleryIntegration()],
        send_default_pii=False,
        debug=debug,
        before_send=_redact_sentry_event,
    )


def _is_sensitive_key(key: object) -> bool:
    normalized_key = str(key).lower()
    return any(sensitive_key in normalized_key for sensitive_key in SENSITIVE_KEYS)


def _redact_event_dict(
    _logger: object,
    _method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    return redact_sensitive_data(event_dict)


def _redact_sentry_event(
    event: dict[str, Any],
    _hint: dict[str, Any],
) -> dict[str, Any]:
    return redact_sensitive_data(event)
