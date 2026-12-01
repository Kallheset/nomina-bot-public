from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import sentry_sdk
import structlog
from telegram import Update


@contextmanager
def bind_telegram_context(update: Update) -> Iterator[None]:
    user = getattr(update, "effective_user", None)
    telegram_id = getattr(user, "id", None)
    context_tokens = {}

    if telegram_id is not None:
        telegram_id_value = str(telegram_id)
        try:
            context_tokens = structlog.contextvars.bind_contextvars(
                telegram_id=telegram_id_value
            )
        except Exception:
            context_tokens = {}
        try:
            sentry_sdk.set_user({"id": telegram_id_value})
        except Exception:
            pass

    try:
        yield
    finally:
        try:
            sentry_sdk.set_user(None)
        except Exception:
            pass
        try:
            structlog.contextvars.reset_contextvars(**context_tokens)
        except Exception:
            pass
