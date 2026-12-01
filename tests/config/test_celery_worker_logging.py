"""The Celery worker must log through Django's LOGGING, not its own setup."""

import logging

from celery.signals import setup_logging


def test_worker_logging_keeps_the_django_celery_handler():
    import nomina.config.celery  # noqa: F401  (registers the signal receiver)

    celery_logger = logging.getLogger("celery")
    saved = list(celery_logger.handlers)
    # Celery's own setup left the "celery" logger without handlers while it
    # still had propagate=False, so "ready", "received" and "succeeded" were
    # dropped. A setup_logging receiver makes Celery skip its setup.
    celery_logger.handlers = []
    try:
        responses = setup_logging.send(
            sender=None, loglevel="INFO", logfile=None, format="", colorize=False
        )

        assert responses, "no setup_logging receiver: Celery would hijack logging"
        assert [type(h).__name__ for h in celery_logger.handlers] == ["StreamHandler"]
        assert celery_logger.propagate is False
        assert celery_logger.getEffectiveLevel() == logging.INFO
    finally:
        celery_logger.handlers = saved
