from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Q, Sum

from nomina.core.models import (
    Anticipo,
    DailyRecord,
    MonthlyRanking,
    NominaRecord,
    WeeklyBonus,
    WeeklyTarget,
)
from nomina.core.payment_calendar import get_next_payment


DAILY_RECORD_SELECTOR_FIELDS = (
    "id",
    "fecha",
    "total_pedidos",
    "agrupados",
    "simples",
    "dist_t1",
    "dist_t2",
    "dist_t3",
    "propinas",
    "created_at",
)

# Keep selector querysets scoped to fields consumed by summaries/templates; deferred
# model fields would otherwise issue hidden follow-up queries during serialization.
WEEKLY_TARGET_SELECTOR_FIELDS = (
    "id",
    "tier1_pedidos",
    "tier2_pedidos",
    "tier3_pedidos",
    "tier1_premio",
    "tier2_premio",
    "tier3_premio",
)

WEEKLY_BONUS_SELECTOR_FIELDS = (
    "id",
    "semana_inicio",
    "tier",
    "bonus_importe",
    "logrado",
    "realizados",
)

NOMINA_RECORD_SELECTOR_FIELDS = tuple(
    field.attname for field in NominaRecord._meta.concrete_fields
)


def _month_end(year: int, month: int) -> date:
    if month == 12:
        return date(year + 1, 1, 1) - timedelta(days=1)
    return date(year, month + 1, 1) - timedelta(days=1)


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _daily_records_for_period(
    user_id: int, start: date, end: date
) -> tuple[DailyRecord, ...]:
    return tuple(
        DailyRecord.objects.filter(user_id=user_id, fecha__gte=start, fecha__lte=end)
        .only(*DAILY_RECORD_SELECTOR_FIELDS)
        .order_by("fecha")
    )


def _weekly_target_for_selector(user_id: int, week_start: date) -> WeeklyTarget | None:
    return (
        WeeklyTarget.objects.filter(user_id=user_id, semana_inicio=week_start)
        .only(*WEEKLY_TARGET_SELECTOR_FIELDS)
        .first()
    )


def _weekly_bonus_for_selector(user_id: int, week_start: date) -> WeeklyBonus | None:
    return (
        WeeklyBonus.objects.filter(user_id=user_id, semana_inicio=week_start)
        .only(*WEEKLY_BONUS_SELECTOR_FIELDS)
        .first()
    )


def _monthly_ranking_prize(user_id: int, year: int, month: int) -> Decimal:
    prizes = list(
        MonthlyRanking.objects.filter(
            user_id=user_id, anio_mes=date(year, month, 1)
        ).values_list("premio", flat=True)[:1]
    )
    return prizes[0] if prizes else Decimal("0")


def _anticipos_total(user_id: int, start: date, end: date) -> Decimal:
    return Anticipo.objects.filter(
        user_id=user_id,
        fecha_cobro__gte=start,
        fecha_cobro__lte=end,
    ).aggregate(total=Sum("importe"))["total"] or Decimal("0")


def _get_final_period_record(user_id: int, period_start: date, period_end: date):
    return (
        NominaRecord.objects.filter(
            user_id=user_id,
            periodo_inicio=period_start,
            periodo_fin=period_end,
        )
        .only(*NOMINA_RECORD_SELECTOR_FIELDS)
        .exclude(tipo="period_lock")
        .filter(
            Q(neto__isnull=False)
            | (Q(bruto__isnull=False) & Q(retenciones__isnull=False))
        )
        .order_by("-created_at", "-id")
        .first()
    )


def _current_payment_range(today: date) -> tuple[date | None, date | None]:
    from nomina.core.payment_calendar import PAYMENT_CALENDAR, get_current_entry

    entry = get_current_entry(today) or get_next_payment(today)
    if entry:
        return entry.period_start, entry.period_end
    if PAYMENT_CALENDAR:
        entry = PAYMENT_CALENDAR[-1]
        return entry.period_start, entry.period_end
    return None, None
