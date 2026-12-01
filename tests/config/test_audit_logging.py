from __future__ import annotations

import logging
from io import StringIO
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from django.contrib.auth import authenticate
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.test import RequestFactory


@contextmanager
def capture_logger(level, logger_name):
    logger = logging.getLogger(logger_name)
    previous_level = logger.level
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    logger.setLevel(level)
    logger.addHandler(handler)
    try:
        yield stream
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


def test_audit_logger_is_configured_for_auth_and_sensitive_events(settings):
    assert "nomina.audit" in settings.LOGGING["loggers"]
    assert settings.LOGGING["loggers"]["nomina.audit"]["level"] == "INFO"
    assert "console" in settings.LOGGING["loggers"]["nomina.audit"]["handlers"]


@pytest.mark.django_db
def test_auth_audit_logs_successful_failed_and_logout_events(django_user_model):
    from nomina.core.audit import log_user_logged_in, log_user_logged_out

    user = django_user_model.objects.create_user(
        username="deploy_admin", password="safe-test-password"
    )
    request = RequestFactory().post(
        "/admin/login/",
        HTTP_USER_AGENT="pytest-browser",
        REMOTE_ADDR="203.0.113.10",
    )

    with capture_logger(logging.INFO, "nomina.audit") as audit_stream:
        user_logged_in.send(sender=user.__class__, request=request, user=user)
        authenticate(
            request=request,
            username="deploy_admin",
            password="wrong-password",
        )
        user_logged_out.send(sender=user.__class__, request=request, user=user)

    messages = audit_stream.getvalue().splitlines()
    assert any("auth.login_success" in message for message in messages)
    assert any("auth.login_failed" in message for message in messages)
    assert any("auth.logout" in message for message in messages)
    assert all("safe-test-password" not in message for message in messages)
    assert all("wrong-password" not in message for message in messages)

    # Keep direct imports used so the test fails if receivers are renamed away.
    assert callable(log_user_logged_in)
    assert callable(log_user_logged_out)


@pytest.mark.django_db
def test_dashboard_sensitive_post_logs_form_action(user_factory):
    from nomina.dashboard.views import cargar_datos_partial

    user = user_factory("audit_dashboard_action")
    actor = SimpleNamespace(
        is_authenticated=True,
        is_staff=True,
        is_active=True,
        username="admin_auditor",
        id=99,
    )
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={
            "form_type": "monthly_ranking",
            "user": user.id,
            "anio_mes": "2099-08",
            "puesto": "1",
        },
        HTTP_USER_AGENT="pytest-browser",
        REMOTE_ADDR="198.51.100.25",
    )
    request.user = actor

    with capture_logger(logging.INFO, "nomina.audit") as audit_stream:
        response = cargar_datos_partial(request)

    assert response.status_code == 200
    messages = audit_stream.getvalue().splitlines()
    assert any("dashboard.sensitive_action" in message for message in messages)
    assert any("form_type=monthly_ranking" in message for message in messages)
    assert any("actor=admin_auditor" in message for message in messages)


def test_http_client_logging_does_not_emit_info_level_request_urls(settings):
    httpx_logger = settings.LOGGING["loggers"]["httpx"]
    httpcore_logger = settings.LOGGING["loggers"]["httpcore"]

    assert httpx_logger["level"] == "WARNING"
    assert httpx_logger["propagate"] is False
    assert httpcore_logger["level"] == "WARNING"
    assert httpcore_logger["propagate"] is False
