from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest

from nomina.dashboard import services as dashboard_services


def _optional_int_param(request: HttpRequest, name: str) -> int | None:
    value = request.GET.get(name)
    if value in (None, ""):
        return None
    return int(value)


def resolve_dashboard_page_selection(
    request: HttpRequest,
    *,
    selected_date_func: Callable[[HttpRequest], date],
    list_users_func: Callable[[object], tuple[object, ...]],
) -> tuple[date, tuple[object, ...], int | None]:
    selected_date = selected_date_func(request)
    if request.user.is_staff or request.user.is_superuser:
        try:
            users = list_users_func(request.user)
        except RuntimeError:
            users = ()
        selected_user_id = (
            dashboard_services.parse_int_param(
                request, "user_id", users[0].id if users else None
            )
            if users
            else None
        )
        return selected_date, users, selected_user_id

    users = list_users_func(request.user)
    requested_user_id = _optional_int_param(request, "user_id")
    if requested_user_id is not None and requested_user_id != request.user.id:
        raise PermissionDenied(
            "No tienes permisos para acceder a los datos de este chofer."
        )
    return selected_date, users, request.user.id


def build_dashboard_page_context(
    request: HttpRequest,
    *,
    today: date,
    selected_date: date,
    users: tuple[object, ...],
    selected_user_id: int | None,
    active_section: str,
    active_partial_url_name_func: Callable[[str], str],
    build_cargar_datos_weekly_context_func: Callable[..., dict[str, object]],
    current_payment_range_func: Callable[[date], tuple[date | None, date | None]],
    format_dashboard_user_func: Callable[[object], str],
    get_user_executive_overview_func: Callable[..., object],
    get_user_monthly_summary_func: Callable[..., object],
    get_user_verification_history_func: Callable[..., object],
    get_user_weekly_summary_func: Callable[..., object],
    money_func: Callable[[object], str],
    selected_date_func: Callable[[HttpRequest], date],
    weekly_progress_context_func: Callable[[object], dict[str, object]],
) -> dict[str, object]:
    anticipo_start, anticipo_end = current_payment_range_func(today)
    initial_partial_template = ""
    initial_partial_context: dict[str, object] = {}
    if users:
        initial_partial_template, initial_partial_context = (
            dashboard_services.build_initial_partial_context(
                request,
                active_section,
                selected_user_id,
                selected_date,
                selected_user_id_func=dashboard_services.parse_int_param,
                selected_date_param_func=dashboard_services.parse_date_param,
                monday_func=dashboard_services.resolve_monday,
                month_end_func=dashboard_services.resolve_month_end,
                money_func=money_func,
                cargar_datos_weekly_context_func=lambda req: build_cargar_datos_weekly_context_func(
                    req,
                    selected_user_id_func=dashboard_services.parse_int_param,
                    selected_date_func=selected_date_func,
                ),
                user_weekly_summary_func=get_user_weekly_summary_func,
                weekly_progress_context_func=weekly_progress_context_func,
                user_monthly_summary_func=get_user_monthly_summary_func,
                user_verification_history_func=get_user_verification_history_func,
                user_executive_overview_func=get_user_executive_overview_func,
                current_payment_range_func=current_payment_range_func,
            )
        )
    context = {
        "users": users,
        "selected_user_id": selected_user_id,
        "active_section": active_section,
        "initial_partial_template": initial_partial_template,
        "initial_partial_context": initial_partial_context,
        "active_partial_url_name": active_partial_url_name_func(active_section),
        "selected_date": selected_date,
        "previous_date": selected_date - timedelta(days=7),
        "next_date": selected_date + timedelta(days=7),
        "today": today,
        "week_start": dashboard_services.resolve_monday(today),
        "month_start": date(today.year, today.month, 1),
        "month_end": dashboard_services.resolve_month_end(today.year, today.month),
        "anticipo_start": anticipo_start,
        "anticipo_end": anticipo_end,
        "format_dashboard_user": format_dashboard_user_func,
    }
    context.update(initial_partial_context)
    return context
