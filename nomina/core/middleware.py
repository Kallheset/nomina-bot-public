from __future__ import annotations

from collections.abc import Callable

import sentry_sdk
import structlog
from django.http import HttpRequest, HttpResponse


class ObservabilityContextMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        try:
            structlog.contextvars.clear_contextvars()
        except Exception:
            pass
        user = getattr(request, "user", None)
        user_id = getattr(user, "id", None)

        if user_id is not None and getattr(user, "is_authenticated", False):
            user_id_value = str(user_id)
            try:
                structlog.contextvars.bind_contextvars(user_id=user_id_value)
            except Exception:
                pass
            try:
                sentry_sdk.set_user({"id": user_id_value})
            except Exception:
                pass

        try:
            return self.get_response(request)
        finally:
            try:
                sentry_sdk.set_user(None)
            except Exception:
                pass
            try:
                structlog.contextvars.clear_contextvars()
            except Exception:
                pass
