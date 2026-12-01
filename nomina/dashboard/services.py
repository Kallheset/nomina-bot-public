from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable, Tuple

from django.http import HttpRequest

from nomina.core.models import (
    DailyRecord,
    WeeklyBonus,
    WeeklyTarget,
)
from nomina.dashboard.forms import (
    AnticipoForm,
    DailyRecordForm,
    MonthlyRankingForm,
    NominaVerificationForm,
    PeriodCloseForm,
    WeeklyBonusForm,
    WeeklyTargetForm,
)


__all__ = (
    "build_cargar_datos_context",
    "build_dashboard_controls_context",
    "build_dashboard_form_from_post",
    "build_initial_partial_context",
    "build_monthly_csv_rows",
    "build_verification_csv_rows",
    "extract_submitted_user_and_date",
    "parse_date_param",
    "parse_int_param",
    "resolve_monday",
    "resolve_month_end",
)


def resolve_monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def resolve_month_end(year: int, month: int) -> date:
    if month == 12:
        return date(year + 1, 1, 1) - timedelta(days=1)
    return date(year, month + 1, 1) - timedelta(days=1)


def parse_int_param(request: HttpRequest, name: str, default: int | None = None) -> int:
    value = request.GET.get(name) or request.POST.get(name)
    if value in (None, ""):
        if default is None:
            raise ValueError(f"Missing required query parameter: {name}")
        return default
    return int(value)


def parse_date_param(
    request: HttpRequest, name: str, default: date | None = None
) -> date:
    value = request.GET.get(name) or request.POST.get(name)
    if value in (None, ""):
        if default is None:
            raise ValueError(f"Missing required query parameter: {name}")
        return default
    return date.fromisoformat(value)


def _payload_value(payload, key: str) -> str:
    return "" if not payload else str(payload.get(key, ""))


def build_verification_csv_rows(records):
    yield [
        "created_at",
        "tipo",
        "estado",
        "source",
        "periodo_inicio",
        "periodo_fin",
        "recibido_simples",
        "recibido_agrupados",
        "recibido_bruto",
        "esperado_simples",
        "esperado_agrupados",
        "esperado_bruto",
        "diff_simples",
        "diff_agrupados",
        "diff_bruto",
        "dist_bonus",
        "propinas",
        "notes",
    ]
    for record in records:
        yield [
            record.created_at.isoformat() if record.created_at else "",
            record.tipo or "",
            record.estado or "",
            record.source or "",
            record.periodo_inicio.isoformat() if record.periodo_inicio else "",
            record.periodo_fin.isoformat() if record.periodo_fin else "",
            _payload_value(record.receipt_payload, "simples") or record.simples or "",
            _payload_value(record.receipt_payload, "agrupados")
            or record.agrupados
            or "",
            _payload_value(record.receipt_payload, "bruto") or record.bruto or "",
            _payload_value(record.expected_payload, "simples"),
            _payload_value(record.expected_payload, "agrupados"),
            _payload_value(record.expected_payload, "bruto"),
            _payload_value(record.diff_payload, "simples"),
            _payload_value(record.diff_payload, "agrupados"),
            _payload_value(record.diff_payload, "bruto"),
            record.dist_bonus or "",
            record.propinas or "",
            record.notes or "",
        ]


def build_monthly_csv_rows(summary):
    yield [
        "mes_inicio",
        "mes_fin",
        "dias_trabajados",
        "simples",
        "agrupados",
        "bruto_pedidos",
        "dist",
        "reto_semanal",
        "reto_mes",
        "vehiculo",
        "propinas",
        "ajuste",
        "bruto_total",
        "anticipos",
        "retenciones",
        "neto",
    ]
    if summary.empty:
        return

    yield [
        summary.mes_inicio.isoformat(),
        summary.mes_fin.isoformat(),
        summary.dias_trabajados,
        summary.simples,
        summary.agrupados,
        summary.bruto_pedidos,
        summary.dist,
        summary.reto_semanal,
        summary.reto_mes,
        summary.vehiculo,
        summary.propinas,
        summary.ajuste,
        summary.bruto_total,
        summary.anticipos,
        summary.retenciones,
        summary.neto,
    ]


def build_cargar_datos_context(
    *,
    daily_form: DailyRecordForm | None = None,
    weekly_bonus_form: WeeklyBonusForm | None = None,
    weekly_target_form: WeeklyTargetForm | None = None,
    anticipo_form: AnticipoForm | None = None,
    nomina_verification_form: NominaVerificationForm | None = None,
    period_close_form: PeriodCloseForm | None = None,
    monthly_ranking_form: MonthlyRankingForm | None = None,
    success: bool = False,
    submitted_form_type: str | None = None,
    weekly: Any = None,
    weekly_progress: dict[str, object] | None = None,
    selected_user_id: int | None = None,
    selected_date: date | None = None,
    monday_func: Callable[[date], date] | None = None,
    current_payment_range_func: Callable[[date], tuple[date, date]] | None = None,
) -> dict[str, object]:
    from nomina.dashboard.selectors import _current_payment_range

    common_initial = {"user": selected_user_id} if selected_user_id is not None else {}
    week_start = (
        (monday_func or (lambda day: day - timedelta(days=day.weekday())))(
            selected_date
        )
        if selected_date is not None
        else None
    )
    month_start = (
        date(selected_date.year, selected_date.month, 1)
        if selected_date is not None
        else None
    )
    payment_range = current_payment_range_func or _current_payment_range
    period_start, period_end = (
        payment_range(selected_date) if selected_date is not None else (None, None)
    )
    return {
        "daily_form": daily_form
        or DailyRecordForm(
            initial={
                **common_initial,
                **({"fecha": selected_date} if selected_date is not None else {}),
            }
        ),
        "weekly_bonus_form": weekly_bonus_form
        or WeeklyBonusForm(
            initial={
                **common_initial,
                **({"semana_inicio": week_start} if week_start is not None else {}),
            }
        ),
        "weekly_target_form": weekly_target_form
        or WeeklyTargetForm(
            initial={
                **common_initial,
                **({"semana_inicio": week_start} if week_start is not None else {}),
            }
        ),
        "anticipo_form": anticipo_form
        or AnticipoForm(
            initial={
                **common_initial,
                **({"fecha_cobro": selected_date} if selected_date is not None else {}),
                **(
                    {"periodo_inicio": period_start} if period_start is not None else {}
                ),
                **({"periodo_fin": period_end} if period_end is not None else {}),
            }
        ),
        "nomina_verification_form": nomina_verification_form
        or NominaVerificationForm(
            initial={
                **common_initial,
                **(
                    {"periodo_inicio": period_start} if period_start is not None else {}
                ),
                **({"periodo_fin": period_end} if period_end is not None else {}),
            }
        ),
        "period_close_form": period_close_form
        or PeriodCloseForm(
            initial={
                **common_initial,
                **(
                    {"periodo_inicio": period_start} if period_start is not None else {}
                ),
                **({"periodo_fin": period_end} if period_end is not None else {}),
            }
        ),
        "monthly_ranking_form": monthly_ranking_form
        or MonthlyRankingForm(
            initial={
                **common_initial,
                **({"anio_mes": month_start} if month_start is not None else {}),
            }
        ),
        "success": success,
        "submitted_form_type": submitted_form_type,
        "weekly": weekly,
        "weekly_progress": weekly_progress,
    }


def build_dashboard_controls_context(
    request: HttpRequest,
    section: str,
    selected_date: date,
    *,
    selected_user_id_func: Callable[[HttpRequest, str, int | None], int],
    active_partial_url_name_func: Callable[[str], str],
    list_users_func: Callable[[], tuple[object, ...]] | None = None,
) -> dict[str, object]:
    from nomina.dashboard.selectors import list_users

    users_func = list_users_func or list_users
    try:
        viewer = getattr(request, "user", None)
        try:
            users = users_func(viewer)
        except TypeError:
            users = users_func()
    except RuntimeError:
        users = ()
    selected_user_id = (
        selected_user_id_func(request, "user_id", users[0].id if users else None)
        if users
        else None
    )
    return {
        "users": users,
        "selected_user_id": selected_user_id,
        "active_partial_url_name": active_partial_url_name_func(section),
        "selected_date": selected_date,
        "previous_date": selected_date - timedelta(days=7),
        "next_date": selected_date + timedelta(days=7),
    }


def build_initial_partial_context(
    request: HttpRequest,
    section: str,
    selected_user_id: int | None,
    selected_date: date,
    *,
    selected_user_id_func: Callable[[HttpRequest, str, int | None], int],
    selected_date_param_func: Callable[[HttpRequest, str, date], date],
    monday_func: Callable[[date], date],
    month_end_func: Callable[[int, int], date],
    money_func: Callable[[object], str],
    cargar_datos_weekly_context_func: Callable[[HttpRequest], dict[str, object]],
    user_weekly_summary_func: Callable[..., object] | None = None,
    weekly_progress_context_func: Callable[[object], dict[str, object]] | None = None,
    user_monthly_summary_func: Callable[..., object] | None = None,
    user_verification_history_func: Callable[..., object] | None = None,
    user_executive_overview_func: Callable[..., object] | None = None,
    current_payment_range_func: Callable[[date], tuple[date, date]] | None = None,
) -> tuple[str, dict[str, object]]:
    from nomina.dashboard.selectors import (
        _weekly_progress_context,
        get_user_executive_overview,
        get_user_monthly_summary,
        get_user_verification_history,
        get_user_weekly_summary,
    )

    get_weekly_summary = user_weekly_summary_func or get_user_weekly_summary
    weekly_progress = weekly_progress_context_func or _weekly_progress_context
    get_monthly_summary = user_monthly_summary_func or get_user_monthly_summary
    get_verification_history = (
        user_verification_history_func or get_user_verification_history
    )
    get_executive_overview = user_executive_overview_func or get_user_executive_overview

    if section == "weekly":
        weekly = get_weekly_summary(
            user_id=selected_user_id_func(request, "user_id", selected_user_id),
            week_start=selected_date_param_func(
                request, "week_start", monday_func(selected_date)
            ),
        )
        return "partials/dashboard/weekly.html", {
            "weekly": weekly,
            "weekly_progress": weekly_progress(weekly),
            "money": money_func,
            "selected_user_id": selected_user_id_func(
                request, "user_id", selected_user_id
            ),
            "is_dashboard_admin": bool(
                getattr(request.user, "is_staff", False)
                or getattr(request.user, "is_superuser", False)
            ),
        }
    if section == "monthly":
        user_id = selected_user_id_func(request, "user_id", selected_user_id)
        year = selected_user_id_func(request, "year", selected_date.year)
        month = selected_user_id_func(request, "month", selected_date.month)
        monthly = get_monthly_summary(
            user_id=user_id,
            year=year,
            month=month,
        )
        return "partials/dashboard/monthly.html", {
            "monthly": monthly,
            "money": money_func,
            "year": year,
            "month": month,
            "user_id": user_id,
            "export_query": request.GET.urlencode(),
        }
    if section == "cargar-datos":
        weekly_context = cargar_datos_weekly_context_func(request)
        return "partials/dashboard/cargar_datos.html", build_cargar_datos_context(
            selected_user_id=selected_user_id,
            selected_date=selected_date,
            monday_func=monday_func,
            current_payment_range_func=current_payment_range_func,
            **weekly_context,
        )
    if section == "verifications":
        month_start = date(selected_date.year, selected_date.month, 1)
        month_end = month_end_func(selected_date.year, selected_date.month)
        verifications = get_verification_history(
            user_id=selected_user_id_func(request, "user_id", selected_user_id),
            month_start=selected_date_param_func(request, "month_start", month_start),
            month_end=selected_date_param_func(request, "month_end", month_end),
        )
        return "partials/dashboard/verifications.html", {
            "verifications": verifications,
            "money": money_func,
            "export_query": request.GET.urlencode(),
        }

    overview = get_executive_overview(
        user_id=selected_user_id_func(request, "user_id", selected_user_id),
        year=selected_user_id_func(request, "year", selected_date.year),
        month=selected_user_id_func(request, "month", selected_date.month),
        reference_date=selected_date,
    )
    return "partials/dashboard/overview.html", {
        "overview": overview,
        "money": money_func,
    }


def _daily_record_form_from_post(request: HttpRequest) -> DailyRecordForm:
    existing_record = None
    user_id = request.POST.get("user")
    fecha = request.POST.get("fecha")
    if user_id and fecha:
        existing_record = DailyRecord.objects.filter(
            user_id=user_id, fecha=fecha
        ).first()
    return (
        DailyRecordForm(request.POST, instance=existing_record)
        if existing_record
        else DailyRecordForm(request.POST)
    )


def _weekly_bonus_form_from_post(request: HttpRequest) -> WeeklyBonusForm:
    existing_bonus = None
    user_id = request.POST.get("user")
    semana_inicio = request.POST.get("semana_inicio")
    if user_id and semana_inicio:
        existing_bonus = WeeklyBonus.objects.filter(
            user_id=user_id, semana_inicio=semana_inicio
        ).first()
    return (
        WeeklyBonusForm(request.POST, instance=existing_bonus)
        if existing_bonus
        else WeeklyBonusForm(request.POST)
    )


def _weekly_target_form_from_post(request: HttpRequest) -> WeeklyTargetForm:
    existing_target = None
    user_id = request.POST.get("user")
    semana_inicio = request.POST.get("semana_inicio")
    if user_id and semana_inicio:
        existing_target = WeeklyTarget.objects.filter(
            user_id=user_id, semana_inicio=semana_inicio
        ).first()
    return (
        WeeklyTargetForm(request.POST, instance=existing_target)
        if existing_target
        else WeeklyTargetForm(request.POST)
    )


def build_dashboard_form_from_post(request: HttpRequest, form_type: str):
    form_builders = {
        "daily_record": _daily_record_form_from_post,
        "weekly_bonus": _weekly_bonus_form_from_post,
        "weekly_target": _weekly_target_form_from_post,
        "anticipo": lambda req: AnticipoForm(req.POST),
        "nomina_verification": lambda req: NominaVerificationForm(req.POST),
        "period_close": lambda req: PeriodCloseForm(req.POST),
        "monthly_ranking": lambda req: MonthlyRankingForm(req.POST),
    }
    return form_builders.get(form_type, _daily_record_form_from_post)(request)


def extract_submitted_user_and_date(
    request: HttpRequest, selected_date_func: Callable[[HttpRequest], date]
) -> Tuple[int | None, date | None]:
    try:
        selected_user_id = int(request.POST.get("user") or "")
        submitted_date = request.POST.get("fecha") or request.POST.get("semana_inicio")
        selected_date = (
            date.fromisoformat(submitted_date)
            if submitted_date
            else selected_date_func(request)
        )
        return selected_user_id, selected_date
    except ValueError:
        return None, None
