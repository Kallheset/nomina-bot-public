from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Q as Q, Sum as Sum
from nomina.core import services
from nomina.core.models import (
    Anticipo as Anticipo,
    DailyRecord as DailyRecord,
    MonthlyRanking as MonthlyRanking,
    NominaRecord,
    WeeklyBonus,
    WeeklyTarget,
)
from nomina.core.payment_calendar import (
    PAYMENT_CALENDAR,
    get_next_payment,
)
from nomina.dashboard.summaries import (
    AnticipoPeriodSummary,
    DashboardUser,
    MonthlyDashboardSummary,
    WeeklyBonusSummary,
    WeeklyDailyRecord,
    WeeklySummary,
    WeeklyTargetTier,
    build_executive_overview,
)
from nomina.dashboard import selector_queries as _selector_queries
from nomina.dashboard.selector_queries import (
    DAILY_RECORD_SELECTOR_FIELDS,
    NOMINA_RECORD_SELECTOR_FIELDS,
    WEEKLY_BONUS_SELECTOR_FIELDS,
    WEEKLY_TARGET_SELECTOR_FIELDS,
)


__all__ = (
    "build_cargar_datos_weekly_context",
    "get_user_executive_overview",
    "get_user_monthly_summary",
    "get_user_period_summary",
    "get_user_verification_history",
    "get_user_weekly_summary",
    "list_users",
)


def _telegram_chat_id(user) -> int | None:
    profile = getattr(user, "telegram_profile", None)
    return getattr(profile, "telegram_chat_id", None)


def dashboard_user_from_auth_user(user) -> DashboardUser:
    return DashboardUser(
        id=user.id,
        username=user.username,
        telegram_id=_telegram_chat_id(user),
    )


def list_users(viewer=None):
    if viewer is not None and not (viewer.is_staff or viewer.is_superuser):
        return (dashboard_user_from_auth_user(viewer),)

    User = get_user_model()
    return tuple(
        dashboard_user_from_auth_user(user)
        for user in User.objects.select_related("telegram_profile").order_by("id")
    )


def _sync_selector_query_dependencies() -> None:
    _selector_queries.DAILY_RECORD_SELECTOR_FIELDS = DAILY_RECORD_SELECTOR_FIELDS
    _selector_queries.WEEKLY_TARGET_SELECTOR_FIELDS = WEEKLY_TARGET_SELECTOR_FIELDS
    _selector_queries.WEEKLY_BONUS_SELECTOR_FIELDS = WEEKLY_BONUS_SELECTOR_FIELDS
    _selector_queries.NOMINA_RECORD_SELECTOR_FIELDS = NOMINA_RECORD_SELECTOR_FIELDS
    _selector_queries.DailyRecord = DailyRecord
    _selector_queries.WeeklyTarget = WeeklyTarget
    _selector_queries.WeeklyBonus = WeeklyBonus
    _selector_queries.MonthlyRanking = MonthlyRanking
    _selector_queries.Anticipo = Anticipo
    _selector_queries.NominaRecord = NominaRecord
    _selector_queries.Q = Q
    _selector_queries.Sum = Sum
    _selector_queries.get_next_payment = get_next_payment


def _month_end(year: int, month: int) -> date:
    return _selector_queries._month_end(year, month)


def _monday(day: date) -> date:
    return _selector_queries._monday(day)


def _daily_records_for_period(
    user_id: int, start: date, end: date
) -> tuple[DailyRecord, ...]:
    _sync_selector_query_dependencies()
    return _selector_queries._daily_records_for_period(user_id, start, end)


def _weekly_target_for_selector(user_id: int, week_start: date) -> WeeklyTarget | None:
    _sync_selector_query_dependencies()
    return _selector_queries._weekly_target_for_selector(user_id, week_start)


def _weekly_bonus_for_selector(user_id: int, week_start: date) -> WeeklyBonus | None:
    _sync_selector_query_dependencies()
    return _selector_queries._weekly_bonus_for_selector(user_id, week_start)


def _monthly_ranking_prize(user_id: int, year: int, month: int) -> Decimal:
    _sync_selector_query_dependencies()
    return _selector_queries._monthly_ranking_prize(user_id, year, month)


def _anticipos_total(user_id: int, start: date, end: date) -> Decimal:
    _sync_selector_query_dependencies()
    return _selector_queries._anticipos_total(user_id, start, end)


def _get_final_period_record(user_id: int, period_start: date, period_end: date):
    _sync_selector_query_dependencies()
    return _selector_queries._get_final_period_record(user_id, period_start, period_end)


def _current_payment_range(today: date) -> tuple[date | None, date | None]:
    _sync_selector_query_dependencies()
    return _selector_queries._current_payment_range(today)


def get_user_executive_overview(
    *, user_id: int, year: int, month: int, reference_date: date
):
    monthly = get_user_monthly_summary(user_id=user_id, year=year, month=month)
    reference = reference_date
    payment = get_next_payment(reference) or PAYMENT_CALENDAR[-1]
    payment_summary = get_user_period_summary(
        user_id=user_id,
        anticipo_start=payment.period_start,
        anticipo_end=payment.period_end,
        prefer_final=True,
    )
    payment_period_start = payment.period_start
    payment_period_end = payment.period_end
    if payment.payment_type == "nomina" and not payment_summary.is_final:
        month_start = date(payment.period_end.year, payment.period_end.month, 1)
        month_end = _month_end(payment.period_end.year, payment.period_end.month)
        month_summary = get_user_period_summary(
            user_id=user_id,
            anticipo_start=month_start,
            anticipo_end=month_end,
            prefer_final=True,
        )
        if month_summary.is_final:
            payment_summary = month_summary
            payment_period_start = month_start
            payment_period_end = month_end
        else:
            # Si no hay registro final cerrado aún, proyectamos la nómina del mes
            # usando el resumen mensual real (mínimo garantizado, vehículo y descuento de anticipos)
            month_calc = get_user_monthly_summary(
                user_id=user_id,
                year=payment.period_end.year,
                month=payment.period_end.month,
            )
            payment_summary = AnticipoPeriodSummary(
                dias_cargados=month_calc.dias_trabajados,
                bruto_pedidos=month_calc.bruto_pedidos,
                dist_bonus=month_calc.dist,
                propinas=month_calc.propinas,
                reto=month_calc.reto_semanal + month_calc.reto_mes,
                reto_estimado=False,
                bruto_total=month_calc.bruto_total,
                retenciones=month_calc.retenciones,
                neto=month_calc.neto,
                is_final=False,
                total_pedidos=month_calc.total_pedidos,
            )
            payment_period_start = month_start
            payment_period_end = month_end

    return build_executive_overview(
        weekly=get_user_weekly_summary(user_id=user_id, week_start=_monday(reference)),
        anticipo=payment_summary,
        monthly=monthly,
        verifications=get_user_verification_history(
            user_id=user_id, month_start=monthly.mes_inicio, month_end=monthly.mes_fin
        ),
        payment_date=payment.payment_date,
        payment_period_start=payment_period_start,
        payment_period_end=payment_period_end,
    )


def get_user_weekly_summary(*, user_id: int, week_start: date):
    domingo = week_start + timedelta(days=6)
    records = _daily_records_for_period(user_id, week_start, domingo)
    distance_record = _latest_weekly_distance_record(records)
    today = date.today()
    dias_transcurridos = (
        0 if today < week_start else min(7, (min(today, domingo) - week_start).days + 1)
    )
    target = _weekly_target_for_selector(user_id, week_start)
    bonus = _weekly_bonus_for_selector(user_id, week_start)
    base_totals = services.summarize_payroll_records(records)
    reto = (
        bonus.bonus_importe
        if bonus and bonus.logrado
        else _derive_reto_from_target(target, base_totals.pedidos_reto)
    )
    totals = services.summarize_payroll_records(records, reto_semanal=reto)
    return WeeklySummary(
        semana_inicio=week_start,
        domingo=domingo,
        dias_cargados=totals.dias_cargados,
        dias_transcurridos=dias_transcurridos,
        total_pedidos=totals.total_pedidos,
        pedidos_reto=totals.pedidos_reto,
        bruto_pedidos=totals.bruto_pedidos,
        bruto_total=totals.bruto_total,
        total_earnings=totals.bruto_total,
        retenciones=totals.retenciones,
        neto=totals.neto,
        dist_bonus=totals.dist_bonus,
        propinas=totals.propinas,
        reto_semanal=totals.reto_semanal,
        target_tiers=tuple(
            WeeklyTargetTier(objetivo, premio)
            for objetivo, premio in (services.target_to_tiers(target) if target else [])
        ),
        bonus=WeeklyBonusSummary(
            bonus.tier, bonus.bonus_importe, bonus.logrado, bonus.realizados
        )
        if bonus
        else None,
        records=tuple(
            WeeklyDailyRecord(
                fecha=record.fecha,
                total_pedidos=record.total_pedidos,
                simples=record.simples,
                agrupados=record.agrupados,
                dist_t1=record.dist_t1 or 0,
                dist_t2=record.dist_t2 or 0,
                dist_t3=record.dist_t3 or 0,
                dist_bonus=services.calcular_dist_bonus(
                    record.dist_t1 or 0,
                    record.dist_t2 or 0,
                    record.dist_t3 or 0,
                    on=record.fecha,
                ),
                propinas=record.propinas or Decimal("0"),
                captured_at=getattr(record, "created_at", None),
                is_distance_used=record == distance_record,
            )
            for record in records
        ),
    )


def get_user_period_summary(
    *,
    user_id: int,
    anticipo_start: date,
    anticipo_end: date,
    prefer_final: bool = False,
):
    if anticipo_start > anticipo_end:
        raise ValueError("Invalid date range")
    records = _daily_records_for_period(user_id, anticipo_start, anticipo_end)
    reto = _get_period_reto(user_id, records, anticipo_start, anticipo_end)
    totals = services.summarize_payroll_records(records, reto_semanal=reto)
    final_record = (
        _get_final_period_record(user_id, anticipo_start, anticipo_end)
        if prefer_final
        else None
    )
    if final_record:
        bruto_total = final_record.bruto or totals.bruto_total
        retenciones = final_record.retenciones or totals.retenciones
        anticipos = final_record.anticipos_pagados or Decimal("0")
        neto = final_record.neto or (bruto_total - retenciones - anticipos).quantize(
            Decimal("0.01")
        )
        return AnticipoPeriodSummary(
            dias_cargados=totals.dias_cargados,
            bruto_pedidos=totals.bruto_pedidos,
            dist_bonus=totals.dist_bonus,
            propinas=totals.propinas,
            reto=reto,
            reto_estimado=False,
            bruto_total=bruto_total,
            retenciones=retenciones,
            neto=neto,
            is_final=True,
            total_pedidos=totals.total_pedidos,
        )
    return AnticipoPeriodSummary(
        dias_cargados=totals.dias_cargados,
        bruto_pedidos=totals.bruto_pedidos,
        dist_bonus=totals.dist_bonus,
        propinas=totals.propinas,
        reto=reto,
        reto_estimado=False,
        bruto_total=totals.bruto_total,
        retenciones=totals.retenciones,
        neto=totals.neto,
        total_pedidos=totals.total_pedidos,
    )


def get_user_monthly_summary(
    *, user_id: int, year: int, month: int, today: date | None = None
):
    today = today or date.today()
    mes_inicio = date(year, month, 1)
    mes_fin = _month_end(year, month)
    records = _daily_records_for_period(user_id, mes_inicio, mes_fin)
    reto_semanal = _get_period_reto(user_id, records, mes_inicio, mes_fin)
    reto_mes = _monthly_ranking_prize(user_id, year, month)
    anticipo_cutoff = min(today, mes_fin)
    anticipos = Decimal("0")
    if anticipo_cutoff >= mes_inicio:
        anticipos = _anticipos_total(user_id, mes_inicio, anticipo_cutoff)
    base_totals = services.summarize_payroll_records(
        records, reto_semanal=reto_semanal, reto_mes=reto_mes, on=mes_inicio
    )
    ajuste = (
        services.calcular_ajuste_minimo(
            simples=base_totals.simples,
            agrupados=base_totals.agrupados,
            dist_bonus=base_totals.dist_bonus,
            reto_semanal=reto_semanal,
            reto_mes=reto_mes,
            dias_trabajados=base_totals.dias_cargados,
            dias_mes=(mes_fin - mes_inicio).days + 1,
            on=mes_inicio,
        )
        if base_totals.dias_cargados
        else Decimal("0")
    )
    vehiculo = (
        services.rates_for(mes_inicio).vehiculo
        if base_totals.dias_cargados
        else Decimal("0")
    )
    totals = services.summarize_payroll_records(
        records,
        reto_semanal=reto_semanal,
        reto_mes=reto_mes,
        anticipos=anticipos,
        vehiculo=vehiculo,
        ajuste_minimo=ajuste,
        on=mes_inicio,
    )
    final_record = _get_final_period_record(user_id, mes_inicio, mes_fin)
    if final_record:
        ajuste = final_record.ajuste_minimo or totals.ajuste_minimo
        bruto_total = final_record.bruto or totals.bruto_total
        retenciones = final_record.retenciones or totals.retenciones
        anticipos = final_record.anticipos_pagados or anticipos
        neto = final_record.neto or (bruto_total - retenciones - anticipos).quantize(
            Decimal("0.01")
        )
    else:
        bruto_total = totals.bruto_total
        retenciones = totals.retenciones
        neto = totals.neto
    return MonthlyDashboardSummary(
        empty=not bool(records),
        mes_inicio=mes_inicio,
        mes_fin=mes_fin,
        dias_trabajados=totals.dias_cargados,
        dist=totals.dist_bonus,
        propinas=totals.propinas,
        reto_semanal=reto_semanal,
        reto_mes=reto_mes,
        ajuste=ajuste,
        bruto_total=bruto_total,
        retenciones=retenciones,
        anticipos=anticipos,
        neto=neto,
        simples=totals.simples,
        agrupados=totals.agrupados,
        bruto_pedidos=totals.bruto_pedidos,
        vehiculo=totals.vehiculo,
        total_pedidos=totals.total_pedidos,
    )


def get_user_verification_history(*, user_id: int, month_start: date, month_end: date):
    if month_start > month_end:
        raise ValueError("Invalid date range")
    return tuple(
        NominaRecord.objects.filter(
            user_id=user_id, periodo_inicio__gte=month_start, periodo_fin__lte=month_end
        )
        .only(*NOMINA_RECORD_SELECTOR_FIELDS)
        .order_by("-created_at")[:10]
    )


def _get_period_reto(
    user_id: int, records: tuple | list, period_start: date, period_end: date
) -> Decimal:
    total = Decimal("0")
    # Same rule as the bot and FLiiTS: a week's challenge is paid where it ends.
    week_starts = services.reto_week_starts(period_start, period_end)
    if not week_starts:
        return total
    if week_starts[0] < period_start:
        # A week that started in the previous period is judged on all its days.
        records = _daily_records_for_period(user_id, week_starts[0], period_end)
    records_by_week: dict[date, list] = {}
    for record in records:
        week_start = _monday(record.fecha)
        if week_start in week_starts:
            records_by_week.setdefault(week_start, []).append(record)

    # Load all weekly bonuses and targets for the period in two bounded queries.
    # Falling back to per-week lookups here would reintroduce the dashboard N+1.
    bonus_by_week = {
        bonus.semana_inicio: bonus
        for bonus in WeeklyBonus.objects.filter(
            user_id=user_id, semana_inicio__in=week_starts, logrado=True
        ).only(*WEEKLY_BONUS_SELECTOR_FIELDS)
    }
    target_by_week = {
        target.semana_inicio: target
        for target in WeeklyTarget.objects.filter(
            user_id=user_id, semana_inicio__in=week_starts
        ).only("semana_inicio", *WEEKLY_TARGET_SELECTOR_FIELDS)
    }

    for week_start in week_starts:
        bonus = bonus_by_week.get(week_start)
        if bonus:
            total += bonus.bonus_importe
            continue
        week_records = records_by_week.get(week_start)
        if not week_records:
            continue
        week_totals = services.summarize_payroll_records(week_records)
        target = target_by_week.get(week_start) or _default_weekly_target(
            user_id, week_start
        )
        total += _derive_reto_from_target(target, week_totals.pedidos_reto)
    return total


def _default_weekly_target(user_id: int, week_start: date) -> WeeklyTarget | None:
    return None


def _derive_reto_from_target(target: WeeklyTarget | None, pedidos_reto: int) -> Decimal:
    if target is None:
        return Decimal("0")
    reached = [
        (objetivo, premio)
        for objetivo, premio in services.target_to_tiers(target)
        if pedidos_reto >= objetivo
    ]
    if not reached:
        return Decimal("0")
    return max(reached, key=lambda tier: tier[0])[1]


def _latest_weekly_distance_record(records):
    latest = None
    for record in records:
        if any(
            (value or 0) > 0
            for value in (record.dist_t1, record.dist_t2, record.dist_t3)
        ):
            latest = record
    return latest


def _weekly_progress_context(weekly) -> dict[str, object]:
    tiers = tuple(getattr(weekly, "target_tiers", ()) or ())
    base_orders = int(getattr(weekly, "total_pedidos", 0) or 0)
    summary_current = int(getattr(weekly, "pedidos_reto", 0) or 0)

    # weekly.pedidos_reto already includes the correct maximum cumulative distance
    distance_orders = max(0, summary_current - base_orders)
    current = summary_current

    target = max((int(tier.objetivo or 0) for tier in tiers), default=0)
    percent = 0 if target <= 0 else min(100, max(0, int(current * 100 / target)))
    return {
        "current": current,
        "base_orders": base_orders,
        "distance_orders": distance_orders,
        "target": target,
        "percent": percent,
        "tiers": tiers,
    }


def build_cargar_datos_weekly_context(
    request, *, selected_user_id_func, selected_date_func
) -> dict[str, object]:
    try:
        if request.method == "POST":
            user_id = int(request.POST.get("user") or "")
            submitted_date = request.POST.get("semana_inicio") or request.POST.get(
                "fecha"
            )
            week_start = _monday(date.fromisoformat(submitted_date))
        else:
            user_id = selected_user_id_func(request, "user_id")
            week_start = _monday(selected_date_func(request))
    except (KeyError, TypeError, ValueError):
        return {"weekly": None, "weekly_progress": None}

    try:
        weekly = get_user_weekly_summary(user_id=user_id, week_start=week_start)
    except (RuntimeError, ValueError):
        return {"weekly": None, "weekly_progress": None}
    return {"weekly": weekly, "weekly_progress": _weekly_progress_context(weekly)}
