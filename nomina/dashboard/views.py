from __future__ import annotations

import csv
import logging
from datetime import date
from urllib.parse import urlencode
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_POST
from django.shortcuts import render
from django.urls import reverse
from django.template.loader import render_to_string
from nomina.core.audit import log_dashboard_sensitive_action
from nomina.dashboard import services as dashboard_services
from nomina.core import services as core_services
from nomina.dashboard.summaries import (
    format_dashboard_user,
)
from nomina.dashboard.page_context import (
    build_dashboard_page_context,
    resolve_dashboard_page_selection,
)

from nomina.dashboard.selectors import (
    build_cargar_datos_weekly_context,
    _current_payment_range,
    _get_period_reto as _get_period_reto,
    _weekly_progress_context as _weekly_progress_context,
    get_user_executive_overview as get_user_executive_overview,
    get_user_monthly_summary as get_user_monthly_summary,
    get_user_period_summary as get_user_period_summary,
    get_user_verification_history,
    get_user_weekly_summary as get_user_weekly_summary,
    list_users,
)

logger = logging.getLogger(__name__)


def check_dashboard_permission(request: HttpRequest, target_user_id: int | None) -> int:
    """
    Checks if request.user is allowed to view target_user_id.
    Staff/superusers can view any user_id.
    Regular users can only view their own auth user ID.
    """
    if request.user.is_staff or request.user.is_superuser:
        if target_user_id is None:
            raise PermissionDenied("Se requiere un ID de usuario.")
        return target_user_id

    if target_user_id is not None and target_user_id != request.user.id:
        raise PermissionDenied(
            "No tienes permisos para acceder a los datos de este chofer."
        )

    return request.user.id


def _optional_int_param(request: HttpRequest, name: str) -> int | None:
    value = request.GET.get(name)
    if value in (None, ""):
        return None
    return int(value)


def _selected_date(request: HttpRequest) -> date:
    return dashboard_services.parse_date_param(request, "selected_date", date.today())


def _invalid_dashboard_query_response() -> HttpResponse:
    return HttpResponse("Invalid dashboard query parameter", status=400)


def _section_name(request: HttpRequest) -> str:
    section = request.GET.get("section") or request.POST.get("section") or "overview"
    if section not in {
        "overview",
        "weekly",
        "monthly",
        "verifications",
        "cargar-datos",
    }:
        return "overview"
    return section


def _active_partial_url_name(section: str) -> str:
    return {
        "overview": "dashboard-overview-partial",
        "weekly": "dashboard-weekly-partial",
        "monthly": "dashboard-monthly-partial",
        "verifications": "dashboard-verifications-partial",
        "cargar-datos": "dashboard-cargar-datos-partial",
    }[section]


def _is_htmx_request(request: HttpRequest) -> bool:
    return request.headers.get("HX-Request") == "true"


def _render_partial_with_oob_controls(
    request: HttpRequest,
    template_name: str,
    context: dict[str, object],
    *,
    section: str,
    selected_date: date,
) -> HttpResponse:
    response = render(request, template_name, context)
    if _is_htmx_request(request) and isinstance(response, HttpResponse):
        controls_context = dashboard_services.build_dashboard_controls_context(
            request,
            section,
            selected_date,
            selected_user_id_func=dashboard_services.parse_int_param,
            active_partial_url_name_func=_active_partial_url_name,
            list_users_func=list_users,
        )
        controls_context["oob"] = True
        controls_html = render_to_string(
            "partials/dashboard/controls.html", controls_context, request=request
        )
        response.write(controls_html)
        # Push the full state, not just the section, so a reload or a shared
        # link reopens the same rider and week.
        push_params = {"section": section}
        if controls_context["selected_user_id"] is not None:
            push_params["user_id"] = controls_context["selected_user_id"]
        push_params["selected_date"] = selected_date.isoformat()
        response["HX-Push-Url"] = f"{reverse('dashboard')}?{urlencode(push_params)}"
    return response


def money(value: object) -> str:
    decimal = Decimal(str(value or 0))
    return f"{decimal:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


@login_required
@require_POST
def link_telegram(request: HttpRequest) -> JsonResponse:
    bot_username = getattr(settings, "TELEGRAM_BOT_USERNAME", "NominaBot")
    telegram_link = core_services.generate_telegram_deep_link(
        request.user, bot_username
    )
    return JsonResponse({"telegram_link": telegram_link})


@login_required
def dashboard_page(request: HttpRequest) -> HttpResponse:
    today = date.today()
    try:
        selected_date, users, selected_user_id = resolve_dashboard_page_selection(
            request,
            selected_date_func=_selected_date,
            list_users_func=list_users,
        )
        active_section = _section_name(request)
        context = build_dashboard_page_context(
            request,
            today=today,
            selected_date=selected_date,
            users=users,
            selected_user_id=selected_user_id,
            active_section=active_section,
            active_partial_url_name_func=_active_partial_url_name,
            build_cargar_datos_weekly_context_func=build_cargar_datos_weekly_context,
            current_payment_range_func=_current_payment_range,
            format_dashboard_user_func=format_dashboard_user,
            get_user_executive_overview_func=get_user_executive_overview,
            get_user_monthly_summary_func=get_user_monthly_summary,
            get_user_verification_history_func=get_user_verification_history,
            get_user_weekly_summary_func=get_user_weekly_summary,
            money_func=money,
            selected_date_func=_selected_date,
            weekly_progress_context_func=_weekly_progress_context,
        )
    except ValueError:
        return _invalid_dashboard_query_response()
    return render(request, "pages/dashboard/index.html", context)


@login_required
def overview_partial(request: HttpRequest) -> HttpResponse:
    try:
        selected_date = _selected_date(request)
        requested_user_id = dashboard_services.parse_int_param(request, "user_id")
        user_id = check_dashboard_permission(request, requested_user_id)
        overview = get_user_executive_overview(
            user_id=user_id,
            year=dashboard_services.parse_int_param(
                request, "year", selected_date.year
            ),
            month=dashboard_services.parse_int_param(
                request, "month", selected_date.month
            ),
            reference_date=selected_date,
        )
    except ValueError:
        return _invalid_dashboard_query_response()
    return _render_partial_with_oob_controls(
        request,
        "partials/dashboard/overview.html",
        {"overview": overview, "money": money},
        section="overview",
        selected_date=selected_date,
    )


@login_required
def weekly_partial(request: HttpRequest) -> HttpResponse:
    try:
        selected_date = _selected_date(request)
        requested_user_id = dashboard_services.parse_int_param(request, "user_id")
        user_id = check_dashboard_permission(request, requested_user_id)
        weekly = get_user_weekly_summary(
            user_id=user_id,
            week_start=dashboard_services.parse_date_param(
                request,
                "week_start",
                dashboard_services.resolve_monday(selected_date),
            ),
        )
    except ValueError:
        return _invalid_dashboard_query_response()
    return _render_partial_with_oob_controls(
        request,
        "partials/dashboard/weekly.html",
        {
            "weekly": weekly,
            "weekly_progress": _weekly_progress_context(weekly),
            "money": money,
            "selected_user_id": user_id,
            "is_dashboard_admin": request.user.is_staff or request.user.is_superuser,
        },
        section="weekly",
        selected_date=selected_date,
    )


@login_required
@require_POST
def delete_daily_record(request: HttpRequest, user_id: int, fecha: str) -> HttpResponse:
    if not (request.user.is_staff or request.user.is_superuser):
        raise PermissionDenied("No tienes permisos para eliminar registros diarios.")

    try:
        record_date = date.fromisoformat(fecha)
    except ValueError:
        return _invalid_dashboard_query_response()

    try:
        with transaction.atomic():
            deleted = core_services.delete_by_fecha(user_id, record_date)
    except core_services.PeriodLockedError:
        messages.error(
            request,
            "No se puede eliminar un registro de un período cerrado.",
            fail_silently=True,
        )
    else:
        messages.success(
            request,
            "Registro diario eliminado correctamente."
            if deleted
            else "El registro diario ya no existía.",
            fail_silently=True,
        )
        log_dashboard_sensitive_action(
            request,
            form_type="delete_daily_record",
            target_user_id=user_id,
            result=deleted,
        )

    weekly = get_user_weekly_summary(
        user_id=user_id,
        week_start=dashboard_services.resolve_monday(record_date),
    )
    return _render_partial_with_oob_controls(
        request,
        "partials/dashboard/weekly.html",
        {
            "weekly": weekly,
            "weekly_progress": _weekly_progress_context(weekly),
            "money": money,
            "selected_user_id": user_id,
            "is_dashboard_admin": True,
        },
        section="weekly",
        selected_date=record_date,
    )


@login_required
def period_partial(request: HttpRequest) -> HttpResponse:
    today = date.today()
    default_start, default_end = _current_payment_range(today)
    try:
        requested_user_id = dashboard_services.parse_int_param(request, "user_id")
        user_id = check_dashboard_permission(request, requested_user_id)
        period = get_user_period_summary(
            user_id=user_id,
            anticipo_start=dashboard_services.parse_date_param(
                request, "anticipo_start", default_start
            ),
            anticipo_end=dashboard_services.parse_date_param(
                request, "anticipo_end", default_end
            ),
        )
    except ValueError:
        return _invalid_dashboard_query_response()
    return render(
        request, "partials/dashboard/period.html", {"period": period, "money": money}
    )


@login_required
def monthly_partial(request: HttpRequest) -> HttpResponse:
    try:
        selected_date = _selected_date(request)
        requested_user_id = dashboard_services.parse_int_param(request, "user_id")
        user_id = check_dashboard_permission(request, requested_user_id)
        year = dashboard_services.parse_int_param(request, "year", selected_date.year)
        month = dashboard_services.parse_int_param(
            request, "month", selected_date.month
        )
        monthly = get_user_monthly_summary(
            user_id=user_id,
            year=year,
            month=month,
        )
    except ValueError:
        return _invalid_dashboard_query_response()
    return _render_partial_with_oob_controls(
        request,
        "partials/dashboard/monthly.html",
        {
            "monthly": monthly,
            "money": money,
            "year": year,
            "month": month,
            "user_id": user_id,
            "export_query": request.GET.urlencode()
            if not getattr(monthly, "empty", False)
            else "",
        },
        section="monthly",
        selected_date=selected_date,
    )


@login_required
def verifications_partial(request: HttpRequest) -> HttpResponse:
    try:
        selected_date = _selected_date(request)
        month_start = date(selected_date.year, selected_date.month, 1)
        month_end = dashboard_services.resolve_month_end(
            selected_date.year, selected_date.month
        )
        requested_user_id = dashboard_services.parse_int_param(request, "user_id")
        user_id = check_dashboard_permission(request, requested_user_id)
        verifications = get_user_verification_history(
            user_id=user_id,
            month_start=dashboard_services.parse_date_param(
                request, "month_start", month_start
            ),
            month_end=dashboard_services.parse_date_param(
                request, "month_end", month_end
            ),
        )
    except ValueError:
        return _invalid_dashboard_query_response()
    return _render_partial_with_oob_controls(
        request,
        "partials/dashboard/verifications.html",
        {
            "verifications": verifications,
            "money": money,
            "export_query": request.GET.urlencode(),
        },
        section="verifications",
        selected_date=selected_date,
    )


@login_required
def verifications_export(request: HttpRequest) -> HttpResponse:
    try:
        selected_date = _selected_date(request)
        month_start = date(selected_date.year, selected_date.month, 1)
        month_end = dashboard_services.resolve_month_end(
            selected_date.year, selected_date.month
        )
        month_start = dashboard_services.parse_date_param(
            request, "month_start", month_start
        )
        month_end = dashboard_services.parse_date_param(request, "month_end", month_end)
        requested_user_id = dashboard_services.parse_int_param(request, "user_id")
        user_id = check_dashboard_permission(request, requested_user_id)
        verifications = get_user_verification_history(
            user_id=user_id,
            month_start=month_start,
            month_end=month_end,
        )
    except ValueError:
        return _invalid_dashboard_query_response()

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response.write("\ufeff")
    response["Content-Disposition"] = (
        f'attachment; filename="nomina-auditoria-{month_start:%Y-%m}.csv"'
    )
    writer = csv.writer(response, delimiter=";")
    for row in dashboard_services.build_verification_csv_rows(verifications):
        writer.writerow(row)
    return response


@login_required
def monthly_export(
    request: HttpRequest, *, year: int, month: int, user_id: int
) -> HttpResponse:
    """Return a UTF-8 CSV export for the monthly dashboard summary."""
    try:
        user_id = check_dashboard_permission(request, user_id)
        monthly = get_user_monthly_summary(user_id=user_id, year=year, month=month)
    except ValueError:
        return _invalid_dashboard_query_response()

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response.write("\ufeff")
    response["Content-Disposition"] = (
        f'attachment; filename="nomina-mensual-{year:04d}-{month:02d}.csv"'
    )
    writer = csv.writer(response, delimiter=";")
    for row in dashboard_services.build_monthly_csv_rows(monthly):
        writer.writerow(row)
    return response


@login_required
def sync_fliits_action(request: HttpRequest) -> HttpResponse:
    if not (request.user.is_staff or request.user.is_superuser):
        raise PermissionDenied("No tienes permisos para sincronizar.")
    if request.method == "POST":
        try:
            target_user_id = int(request.POST["user_id"])
        except (KeyError, TypeError, ValueError):
            return _invalid_dashboard_query_response()
        target_user_id = check_dashboard_permission(request, target_user_id)
        # The IMAP mailbox holds the reports of SYNC_USERNAME only; syncing it
        # into another driver would store someone else's data.
        mailbox_owner = getattr(settings, "SYNC_USERNAME", "")
        target_username = (
            get_user_model()
            .objects.filter(id=target_user_id)
            .values_list("username", flat=True)
            .first()
        )
        if not mailbox_owner or target_username != mailbox_owner:
            messages.error(
                request,
                "La sincronización de FLiiTS solo sincroniza a "
                f"{mailbox_owner or 'SYNC_USERNAME (sin configurar)'}.",
                fail_silently=True,
            )
        else:
            # The sync reads the IMAP mailbox and can outlast the gunicorn
            # worker timeout, so it runs in Celery. The task retries on its own
            # and reports the result (or final failure) through Telegram.
            try:
                from nomina.core.tasks import sync_fliits_daily_records_task

                sync_fliits_daily_records_task.delay()
                messages.success(
                    request,
                    "Sincronización iniciada: te avisaremos por Telegram "
                    "cuando termine.",
                    fail_silently=True,
                )
            except Exception:
                logger.exception("dashboard.sync_fliits.enqueue_failed")
                messages.error(
                    request,
                    "No se pudo iniciar la sincronización. "
                    "Revisa que Celery esté en marcha.",
                    fail_silently=True,
                )

        section = _section_name(request)
        partial_handlers = {
            "overview": overview_partial,
            "weekly": weekly_partial,
            "monthly": monthly_partial,
            "verifications": verifications_partial,
            "cargar-datos": cargar_datos_partial,
        }
        return partial_handlers[section](request)

    return _invalid_dashboard_query_response()


@login_required
def cargar_datos_partial(request: HttpRequest) -> HttpResponse:
    if not (request.user.is_staff or request.user.is_superuser):
        raise PermissionDenied("No tienes permisos para acceder a esta sección.")
    if request.method == "POST":
        form_type = request.POST.get("form_type", "daily_record")
        form = dashboard_services.build_dashboard_form_from_post(request, form_type)
        if form.is_valid():
            result = form.save()
            log_dashboard_sensitive_action(
                request,
                form_type=form_type,
                target_user_id=request.POST.get("user"),
                result=result,
            )
            selected_user_id, selected_date = (
                dashboard_services.extract_submitted_user_and_date(
                    request, _selected_date
                )
            )
            weekly_context = build_cargar_datos_weekly_context(
                request,
                selected_user_id_func=dashboard_services.parse_int_param,
                selected_date_func=_selected_date,
            )
            messages.success(
                request, "Datos cargados correctamente.", fail_silently=True
            )
            response = render(
                request,
                "partials/dashboard/cargar_datos.html",
                dashboard_services.build_cargar_datos_context(
                    success=True,
                    submitted_form_type=form_type,
                    selected_user_id=selected_user_id,
                    selected_date=selected_date,
                    monday_func=dashboard_services.resolve_monday,
                    current_payment_range_func=_current_payment_range,
                    **weekly_context,
                ),
            )
            return response
        weekly_context = build_cargar_datos_weekly_context(
            request,
            selected_user_id_func=dashboard_services.parse_int_param,
            selected_date_func=_selected_date,
        )
        context = dashboard_services.build_cargar_datos_context(
            daily_form=form if form_type == "daily_record" else None,
            weekly_bonus_form=form if form_type == "weekly_bonus" else None,
            weekly_target_form=form if form_type == "weekly_target" else None,
            anticipo_form=form if form_type == "anticipo" else None,
            nomina_verification_form=form
            if form_type == "nomina_verification"
            else None,
            period_close_form=form if form_type == "period_close" else None,
            monthly_ranking_form=form if form_type == "monthly_ranking" else None,
            success=False,
            submitted_form_type=form_type,
            monday_func=dashboard_services.resolve_monday,
            current_payment_range_func=_current_payment_range,
            **weekly_context,
        )
        messages.error(
            request,
            "Por favor, corrige los errores en el formulario.",
            fail_silently=True,
        )
        response = render(
            request,
            "partials/dashboard/cargar_datos.html",
            context,
            status=422,
        )
        response.status_code = 422
        return response

    try:
        selected_date = _selected_date(request)
        weekly_context = build_cargar_datos_weekly_context(
            request,
            selected_user_id_func=dashboard_services.parse_int_param,
            selected_date_func=_selected_date,
        )
        selected_user_id = _optional_int_param(request, "user_id")
    except ValueError:
        return _invalid_dashboard_query_response()
    return _render_partial_with_oob_controls(
        request,
        "partials/dashboard/cargar_datos.html",
        dashboard_services.build_cargar_datos_context(
            selected_user_id=selected_user_id,
            selected_date=selected_date,
            monday_func=dashboard_services.resolve_monday,
            current_payment_range_func=_current_payment_range,
            **weekly_context,
        ),
        section="cargar-datos",
        selected_date=selected_date,
    )
