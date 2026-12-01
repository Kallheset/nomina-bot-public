from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory


class AuthenticatedUser:
    id = 42
    is_authenticated = True


def test_observability_middleware_binds_authenticated_user_context(monkeypatch):
    from nomina.core import middleware as observability_middleware
    from nomina.core.middleware import ObservabilityContextMiddleware

    bound_contexts = []
    sentry_users = []
    clears = []
    request = RequestFactory().get("/dashboard/")
    request.user = AuthenticatedUser()

    monkeypatch.setattr(
        observability_middleware.structlog.contextvars,
        "bind_contextvars",
        lambda **kwargs: bound_contexts.append(kwargs),
    )
    monkeypatch.setattr(
        observability_middleware.structlog.contextvars,
        "clear_contextvars",
        lambda: clears.append("clear"),
    )
    monkeypatch.setattr(
        observability_middleware.sentry_sdk,
        "set_user",
        lambda user: sentry_users.append(user),
    )

    response = ObservabilityContextMiddleware(lambda received: HttpResponse("ok"))(
        request
    )

    assert response.content == b"ok"
    assert bound_contexts == [{"user_id": "42"}]
    assert sentry_users == [{"id": "42"}, None]
    assert clears == ["clear", "clear"]


def test_observability_middleware_omits_anonymous_user_context(monkeypatch):
    from nomina.core import middleware as observability_middleware
    from nomina.core.middleware import ObservabilityContextMiddleware

    bound_contexts = []
    sentry_users = []
    clears = []
    request = RequestFactory().get("/dashboard/")
    request.user = AnonymousUser()

    monkeypatch.setattr(
        observability_middleware.structlog.contextvars,
        "bind_contextvars",
        lambda **kwargs: bound_contexts.append(kwargs),
    )
    monkeypatch.setattr(
        observability_middleware.structlog.contextvars,
        "clear_contextvars",
        lambda: clears.append("clear"),
    )
    monkeypatch.setattr(
        observability_middleware.sentry_sdk,
        "set_user",
        lambda user: sentry_users.append(user),
    )

    ObservabilityContextMiddleware(lambda received: HttpResponse("ok"))(request)

    assert bound_contexts == []
    assert sentry_users == [None]
    assert clears == ["clear", "clear"]


def test_observability_middleware_is_registered_after_authentication(settings):
    middleware = list(settings.MIDDLEWARE)

    assert "nomina.core.middleware.ObservabilityContextMiddleware" in middleware
    assert middleware.index(
        "django.contrib.auth.middleware.AuthenticationMiddleware"
    ) < middleware.index("nomina.core.middleware.ObservabilityContextMiddleware")
