from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError

from nomina.core.models import MonthlyRanking, WeeklyBonus, WeeklyTarget

from .math import summarize_payroll_records
from .records import get_semana
from .types import WeeklyReportPayload, raise_period_locked_if_lock_validation

__all__ = [
    "MonthlyRanking",
    "WeeklyBonus",
    "WeeklyReportPayload",
    "WeeklyTarget",
    "build_weekly_report_payload",
    "get_premio_ranking_mes",
    "get_premio_ranking_periodo",
    "get_reto_semanal_mes",
    "get_reto_semanal_periodo",
    "reto_week_bounds",
    "reto_week_starts",
    "get_weekly_target",
    "save_monthly_ranking",
    "save_weekly_bonus",
    "save_weekly_target",
    "target_to_tiers",
    "weekly_report_payload_from_dict",
    "weekly_report_payload_to_dict",
    "_select_weekly_report_target",
]


def _select_weekly_report_target(
    pedidos_reto: int, tiers: list[tuple[int, Decimal]]
) -> tuple[int | None, Decimal, bool]:
    if not tiers:
        return None, Decimal("0.00"), False

    ordered_tiers = sorted(tiers, key=lambda item: item[0])
    for objetivo, premio in ordered_tiers:
        if pedidos_reto < objetivo:
            return objetivo, premio, False

    objetivo, premio = ordered_tiers[-1]
    return objetivo, premio, True


def build_weekly_report_payload(user_id: int, week_start: date) -> WeeklyReportPayload:
    records = get_semana(user_id, week_start)
    summary = summarize_payroll_records(records)
    target = get_weekly_target(user_id, week_start)
    tiers = target_to_tiers(target) if target else []
    objetivo, premio, logrado = _select_weekly_report_target(
        summary.pedidos_reto, tiers
    )
    porcentaje = (
        (Decimal(summary.pedidos_reto) * Decimal("100") / Decimal(objetivo)).quantize(
            Decimal("0.01")
        )
        if objetivo
        else Decimal("0.00")
    )

    return WeeklyReportPayload(
        user_id=user_id,
        semana_inicio=week_start,
        semana_fin=week_start + timedelta(days=6),
        dias_cargados=summary.dias_cargados,
        total_pedidos=summary.total_pedidos,
        pedidos_reto=summary.pedidos_reto,
        dist_bonus=summary.dist_bonus.quantize(Decimal("0.01")),
        propinas=summary.propinas.quantize(Decimal("0.01")),
        reto_semanal_objetivo=objetivo,
        reto_semanal_porcentaje=porcentaje,
        reto_semanal_premio=premio.quantize(Decimal("0.01")),
        reto_semanal_logrado=logrado,
    )


def weekly_report_payload_to_dict(payload: WeeklyReportPayload) -> dict[str, object]:
    return {
        "user_id": payload.user_id,
        "semana_inicio": payload.semana_inicio.isoformat(),
        "semana_fin": payload.semana_fin.isoformat(),
        "dias_cargados": payload.dias_cargados,
        "total_pedidos": payload.total_pedidos,
        "pedidos_reto": payload.pedidos_reto,
        "dist_bonus": str(payload.dist_bonus),
        "propinas": str(payload.propinas),
        "reto_semanal_objetivo": payload.reto_semanal_objetivo,
        "reto_semanal_porcentaje": str(payload.reto_semanal_porcentaje),
        "reto_semanal_premio": str(payload.reto_semanal_premio),
        "reto_semanal_logrado": payload.reto_semanal_logrado,
    }


def weekly_report_payload_from_dict(payload: dict[str, object]) -> WeeklyReportPayload:
    return WeeklyReportPayload(
        user_id=int(payload["user_id"]),
        semana_inicio=date.fromisoformat(str(payload["semana_inicio"])),
        semana_fin=date.fromisoformat(str(payload["semana_fin"])),
        dias_cargados=int(payload["dias_cargados"]),
        total_pedidos=int(payload["total_pedidos"]),
        pedidos_reto=int(payload["pedidos_reto"]),
        dist_bonus=Decimal(str(payload["dist_bonus"])),
        propinas=Decimal(str(payload["propinas"])),
        reto_semanal_objetivo=(
            int(payload["reto_semanal_objetivo"])
            if payload.get("reto_semanal_objetivo") is not None
            else None
        ),
        reto_semanal_porcentaje=Decimal(str(payload["reto_semanal_porcentaje"])),
        reto_semanal_premio=Decimal(str(payload["reto_semanal_premio"])),
        reto_semanal_logrado=bool(payload["reto_semanal_logrado"]),
    )


def save_weekly_bonus(
    user_id: int, semana_inicio: date, tier: int, importe: Decimal, realizados: int = 0
) -> WeeklyBonus:
    try:
        bonus, _ = WeeklyBonus.objects.update_or_create(
            user_id=user_id,
            semana_inicio=semana_inicio,
            defaults={
                "tier": tier,
                "bonus_importe": importe,
                "logrado": True,
                "realizados": realizados,
            },
        )
    except ValidationError as exc:
        raise_period_locked_if_lock_validation(exc)
        raise
    return bonus


def get_reto_semanal_mes(user_id: int, anio: int, mes: int) -> Decimal:
    mes_inicio = date(anio, mes, 1)
    mes_fin = (
        date(anio + 1, 1, 1) - timedelta(days=1)
        if mes == 12
        else date(anio, mes + 1, 1) - timedelta(days=1)
    )
    return get_reto_semanal_periodo(user_id, mes_inicio, mes_fin)


def reto_week_bounds(inicio: date, fin: date) -> tuple[date, date]:
    """Range of week starts whose challenge is paid in [inicio, fin].

    FLiiTS pays a weekly challenge in the period where its week ends, so a
    week split across two periods belongs to the later one.
    """
    return inicio - timedelta(days=6), fin - timedelta(days=6)


def reto_week_starts(inicio: date, fin: date) -> list[date]:
    """Mondays of the weeks whose challenge is paid in [inicio, fin]."""
    first, last = reto_week_bounds(inicio, fin)
    monday = first + timedelta(days=(7 - first.weekday()) % 7)
    weeks = []
    while monday <= last:
        weeks.append(monday)
        monday += timedelta(weeks=1)
    return weeks


def get_reto_semanal_periodo(user_id: int, inicio: date, fin: date) -> Decimal:
    first, last = reto_week_bounds(inicio, fin)
    return sum(
        (
            bonus.bonus_importe
            for bonus in WeeklyBonus.objects.filter(
                user_id=user_id,
                semana_inicio__gte=first,
                semana_inicio__lte=last,
                logrado=True,
            )
        ),
        Decimal("0"),
    )


def save_monthly_ranking(
    user_id: int, anio_mes: date, puesto: int, premio: Decimal
) -> MonthlyRanking:
    try:
        ranking, _ = MonthlyRanking.objects.update_or_create(
            user_id=user_id,
            anio_mes=anio_mes,
            defaults={"puesto": puesto, "premio": premio},
        )
    except ValidationError as exc:
        raise_period_locked_if_lock_validation(exc)
        raise
    return ranking


def get_premio_ranking_mes(user_id: int, anio: int, mes: int) -> Decimal:
    ranking = MonthlyRanking.objects.filter(
        user_id=user_id, anio_mes=date(anio, mes, 1)
    ).first()
    return ranking.premio if ranking else Decimal("0")


def get_premio_ranking_periodo(user_id: int, inicio: date, fin: date) -> Decimal:
    if inicio.day != 1 or inicio.year != fin.year or inicio.month != fin.month:
        return Decimal("0")
    mes_fin = (
        date(inicio.year + 1, 1, 1) - timedelta(days=1)
        if inicio.month == 12
        else date(inicio.year, inicio.month + 1, 1) - timedelta(days=1)
    )
    if fin != mes_fin:
        return Decimal("0")
    return get_premio_ranking_mes(user_id, inicio.year, inicio.month)


def save_weekly_target(
    user_id: int,
    semana_inicio: date,
    tier1_pedidos: int,
    tier2_pedidos: int,
    tier3_pedidos: int,
    tier1_premio: Decimal,
    tier2_premio: Decimal,
    tier3_premio: Decimal,
) -> WeeklyTarget:
    try:
        target, _ = WeeklyTarget.objects.update_or_create(
            user_id=user_id,
            semana_inicio=semana_inicio,
            defaults={
                "tier1_pedidos": tier1_pedidos,
                "tier2_pedidos": tier2_pedidos,
                "tier3_pedidos": tier3_pedidos,
                "tier1_premio": tier1_premio,
                "tier2_premio": tier2_premio,
                "tier3_premio": tier3_premio,
            },
        )
    except ValidationError as exc:
        raise_period_locked_if_lock_validation(exc)
        raise
    return target


def get_weekly_target(user_id: int, semana_inicio: date) -> WeeklyTarget | None:
    return WeeklyTarget.objects.filter(
        user_id=user_id, semana_inicio=semana_inicio
    ).first()


def target_to_tiers(target: WeeklyTarget) -> list[tuple[int, Decimal]]:
    return [
        (target.tier1_pedidos, target.tier1_premio),
        (target.tier2_pedidos, target.tier2_premio),
        (target.tier3_pedidos, target.tier3_premio),
    ]
