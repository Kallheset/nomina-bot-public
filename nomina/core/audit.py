from __future__ import annotations

import ipaddress
import logging
from typing import Any

from django.contrib.auth.signals import (
    user_logged_in,
    user_logged_out,
    user_login_failed,
)
from django.dispatch import receiver
from django.http import HttpRequest


audit_logger = logging.getLogger("nomina.audit")


def _mask_ip(ip_str: str) -> str:
    """Mask IP for PII protection (e.g. 192.168.1.100 -> 192.168.1.0)."""
    if ip_str == "-" or not ip_str:
        return ip_str
    try:
        ip = ipaddress.ip_address(ip_str)
        if ip.version == 4:
            return str(
                ipaddress.IPv4Network(f"{ip_str}/24", strict=False).network_address
            )
        elif ip.version == 6:
            return str(
                ipaddress.IPv6Network(f"{ip_str}/48", strict=False).network_address
            )
    except ValueError:
        pass
    return ip_str


def _request_ip(request: HttpRequest | None) -> str:
    if request is None:
        return "-"
    forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded_for:
        raw_ip = forwarded_for.split(",", 1)[0].strip()
    else:
        raw_ip = request.META.get("REMOTE_ADDR", "-")
    return _mask_ip(raw_ip)


def _request_user_agent(request: HttpRequest | None) -> str:
    if request is None:
        return "-"
    return request.META.get("HTTP_USER_AGENT", "-")


def _actor_label(user: Any) -> str:
    if user is None:
        return "anonymous"
    username = getattr(user, "get_username", None)
    if callable(username):
        return username() or "unknown"
    return getattr(user, "username", None) or "unknown"


@receiver(user_logged_in, dispatch_uid="nomina.audit.user_logged_in")
def log_user_logged_in(sender, request, user, **kwargs) -> None:
    audit_logger.info(
        "auth.login_success actor=%s actor_id=%s ip=%s user_agent=%s",
        _actor_label(user),
        getattr(user, "id", "-"),
        _request_ip(request),
        _request_user_agent(request),
    )


@receiver(user_logged_out, dispatch_uid="nomina.audit.user_logged_out")
def log_user_logged_out(sender, request, user, **kwargs) -> None:
    audit_logger.info(
        "auth.logout actor=%s actor_id=%s ip=%s user_agent=%s",
        _actor_label(user),
        getattr(user, "id", "-"),
        _request_ip(request),
        _request_user_agent(request),
    )


@receiver(user_login_failed, dispatch_uid="nomina.audit.user_login_failed")
def log_user_login_failed(sender, credentials, request, **kwargs) -> None:
    username = credentials.get("username") or credentials.get("email") or "-"
    audit_logger.warning(
        "auth.login_failed username=%s ip=%s user_agent=%s",
        username,
        _request_ip(request),
        _request_user_agent(request),
    )


def log_dashboard_sensitive_action(
    request: HttpRequest,
    *,
    form_type: str,
    target_user_id: int | str | None,
    result: object | None = None,
) -> None:
    result_label = result.__class__.__name__ if result is not None else "-"
    result_id = getattr(result, "id", "-")
    audit_logger.info(
        "dashboard.sensitive_action form_type=%s actor=%s actor_id=%s "
        "target_user_id=%s ip=%s user_agent=%s object=%s object_id=%s",
        form_type,
        _actor_label(getattr(request, "user", None)),
        getattr(getattr(request, "user", None), "id", "-"),
        target_user_id or "-",
        _request_ip(request),
        _request_user_agent(request),
        result_label,
        result_id,
    )
