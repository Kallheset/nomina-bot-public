from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable

from nomina.core.models import Anticipo, DailyRecord

from .constants import ALERTA_UMBRAL, rates_for
from .types import PayrollTotals

__all__ = [
    "calcular_ajuste_minimo",
    "count_worked_days",
    "calcular_ajuste_y_total_anticipos",
    "calcular_bruto",
    "calcular_dist_bonus",
    "calcular_pedidos_reto",
    "calcular_premio_ranking",
    "calcular_retenciones",
    "calcular_reto_semanal",
    "calcular_simples",
    "calcular_totales",
    "evaluar_alertas",
    "get_period_dist_bonus",
    "get_period_pedidos_reto",
    "get_weekly_cumulative_distance_totals",
    "pedidos_para_siguiente_reto",
    "summarize_payroll_records",
    "verificar_nomina",
    "_semana_inicio",
]


def calcular_simples(total: int, agrupados: Decimal) -> Decimal:
    return Decimal(total) - (2 * agrupados)


def count_worked_days(records: Iterable[DailyRecord]) -> int:
    """Days with orders; 0-order rows only hold a synced week's distance."""
    return sum(1 for record in records if (record.total_pedidos or 0) > 0)


def _first_day(records: Iterable[DailyRecord]) -> date | None:
    """The day whose rates apply to a set of records (periods stay in a month)."""
    return min((record.fecha for record in records), default=None)


def calcular_dist_bonus(
    t1: int, t2: int, t3: int, *, on: date | None = None
) -> Decimal:
    rates = rates_for(on)
    return (
        Decimal(t1) * rates.tarifa_dist_t1
        + Decimal(t2) * rates.tarifa_dist_t2
        + Decimal(t3) * rates.tarifa_dist_t3
    )


def calcular_reto_semanal(
    realizados: int, *, on: date | None = None
) -> tuple[int | None, Decimal]:
    for objetivo, premio in rates_for(on).reto_tiers:
        if realizados >= objetivo:
            return objetivo, premio
    return None, Decimal("0")


def calcular_premio_ranking(puesto: int | None, *, on: date | None = None) -> Decimal:
    if puesto is None:
        return Decimal("0")
    return rates_for(on).ranking_premios.get(puesto, Decimal("0"))


def calcular_bruto(
    simples: Decimal,
    agrupados: Decimal,
    dist_bonus: Decimal = Decimal("0"),
    reto_semanal: Decimal = Decimal("0"),
    reto_mes: Decimal = Decimal("0"),
    vehiculo: Decimal | None = None,
    propinas: Decimal = Decimal("0"),
    ajuste_minimo: Decimal = Decimal("0"),
    *,
    on: date | None = None,
) -> Decimal:
    """Gross pay with the rates in force on ``on``; ``vehiculo`` defaults to its own."""
    rates = rates_for(on)
    if vehiculo is None:
        vehiculo = rates.vehiculo
    return (
        simples * rates.tarifa_simple
        + agrupados * rates.tarifa_agrupado
        + dist_bonus
        + reto_semanal
        + reto_mes
        + vehiculo
        + propinas
        + ajuste_minimo
    )


def calcular_retenciones(
    bruto: Decimal, vehiculo: Decimal, propinas: Decimal, *, on: date | None = None
) -> Decimal:
    rates = rates_for(on)
    base = bruto - vehiculo - propinas
    return (base * (rates.irpf_rate + rates.ss_rate)).quantize(Decimal("0.01"))


def summarize_payroll_records(
    records: Iterable[DailyRecord],
    *,
    reto_semanal: Decimal = Decimal("0"),
    reto_mes: Decimal = Decimal("0"),
    anticipos: Decimal = Decimal("0"),
    vehiculo: Decimal = Decimal("0"),
    ajuste_minimo: Decimal = Decimal("0"),
    retenciones_override: Decimal | None = None,
    on: date | None = None,
) -> PayrollTotals:
    """``on`` picks the rates; it defaults to the first day of ``records``."""
    records = list(records)
    on = on or _first_day(records)
    simples = sum((record.simples for record in records), Decimal("0"))
    agrupados = sum((record.agrupados for record in records), Decimal("0"))
    propinas = sum(
        (record.propinas or Decimal("0") for record in records), Decimal("0")
    )
    dist_bonus = get_period_dist_bonus(records, on=on)
    bruto_pedidos = calcular_bruto(
        simples,
        agrupados,
        dist_bonus=dist_bonus,
        vehiculo=Decimal("0"),
        on=on,
    ).quantize(Decimal("0.01"))
    bruto_total = calcular_bruto(
        simples,
        agrupados,
        dist_bonus=dist_bonus,
        reto_semanal=reto_semanal,
        reto_mes=reto_mes,
        vehiculo=vehiculo,
        propinas=propinas,
        ajuste_minimo=ajuste_minimo,
        on=on,
    ).quantize(Decimal("0.01"))
    retenciones = (
        retenciones_override.quantize(Decimal("0.01"))
        if retenciones_override is not None
        else calcular_retenciones(bruto_total, vehiculo, propinas, on=on)
        if records
        else Decimal("0.00")
    )
    return PayrollTotals(
        dias_cargados=count_worked_days(records),
        total_pedidos=sum(record.total_pedidos for record in records),
        pedidos_reto=get_period_pedidos_reto(records),
        simples=simples,
        agrupados=agrupados,
        dist_bonus=dist_bonus,
        propinas=propinas,
        reto_semanal=reto_semanal,
        reto_mes=reto_mes,
        bruto_pedidos=bruto_pedidos,
        vehiculo=vehiculo,
        ajuste_minimo=ajuste_minimo,
        bruto_total=bruto_total,
        retenciones=retenciones,
        anticipos=anticipos,
        neto=(bruto_total - retenciones - anticipos).quantize(Decimal("0.01")),
    )


def calcular_pedidos_reto(
    total_pedidos: int, dist_t1: int, dist_t2: int, dist_t3: int
) -> int:
    return total_pedidos + dist_t1 + dist_t2 + dist_t3 * 2


def pedidos_para_siguiente_reto(
    realizados: int,
    tiers: list[tuple[int, Decimal]] | None = None,
    *,
    on: date | None = None,
) -> dict[int, int]:
    effective_tiers = tiers if tiers is not None else rates_for(on).reto_tiers
    return {objetivo: max(0, objetivo - realizados) for objetivo, _ in effective_tiers}


def calcular_ajuste_minimo(
    simples: Decimal,
    agrupados: Decimal,
    dist_bonus: Decimal,
    reto_semanal: Decimal,
    reto_mes: Decimal,
    dias_trabajados: int,
    dias_mes: int = 30,
    *,
    on: date | None = None,
) -> Decimal:
    rates = rates_for(on)
    bruto_base = (
        simples * rates.tarifa_simple
        + agrupados * rates.tarifa_agrupado
        + dist_bonus
        + reto_semanal
        + reto_mes
    )
    proporcional = (
        rates.minimo_garantizado_37h * Decimal(dias_trabajados) / Decimal(dias_mes)
    ).quantize(Decimal("0.01"))
    return max(Decimal("0"), proporcional - bruto_base)


def verificar_nomina(
    simples_real: Decimal,
    agrupados_real: Decimal,
    bruto_real: Decimal,
    simples_nomina: Decimal,
    agrupados_nomina: Decimal,
    bruto_nomina: Decimal,
    tolerancia: Decimal = Decimal("0.05"),
) -> dict[str, object]:
    diffs = {
        "simples": simples_real - simples_nomina,
        "agrupados": agrupados_real - agrupados_nomina,
        "bruto": bruto_real - bruto_nomina,
    }
    return {
        "ok": all(abs(value) <= tolerancia for value in diffs.values()),
        "diferencias": diffs,
    }


def evaluar_alertas(
    realizados: int,
    tiers: list[tuple[int, Decimal]] | None = None,
    *,
    on: date | None = None,
) -> list[str]:
    effective_tiers = tiers if tiers is not None else rates_for(on).reto_tiers
    faltantes = pedidos_para_siguiente_reto(realizados, effective_tiers)
    return [
        f"⚡ ¡Solo faltan {faltan} pedidos para el nivel {objetivo} (+{premio} €)!"
        for objetivo, premio in effective_tiers
        if 0 < (faltan := faltantes[objetivo]) <= ALERTA_UMBRAL
    ]


def calcular_totales(records: Iterable[DailyRecord]) -> dict[str, Decimal]:
    materialized = list(records)
    return {
        "simples": sum((record.simples for record in materialized), Decimal("0")),
        "agrupados": sum((record.agrupados for record in materialized), Decimal("0")),
        "propinas": sum(
            (record.propinas or Decimal("0") for record in materialized), Decimal("0")
        ),
    }


def calcular_ajuste_y_total_anticipos(
    simples: Decimal,
    agrupados: Decimal,
    dist_bonus: Decimal,
    reto_semanal: Decimal,
    reto_mes: Decimal,
    dias_trabajados: int,
    anticipos: Iterable[Anticipo],
    *,
    on: date | None = None,
) -> tuple[Decimal, Decimal]:
    return (
        calcular_ajuste_minimo(
            simples=simples,
            agrupados=agrupados,
            dist_bonus=dist_bonus,
            reto_semanal=reto_semanal,
            reto_mes=reto_mes,
            dias_trabajados=dias_trabajados,
            on=on,
        ),
        sum((anticipo.importe for anticipo in anticipos), Decimal("0")),
    )


def _semana_inicio(fecha: date) -> date:
    return fecha - timedelta(days=fecha.weekday())


def get_weekly_cumulative_distance_totals(
    records: Iterable[DailyRecord],
) -> tuple[int, int, int]:
    last_by_week: dict[date, DailyRecord] = {}
    for record in sorted(records, key=lambda item: item.fecha):
        week_start = _semana_inicio(record.fecha)
        has_distance = any(
            (value or 0) > 0
            for value in (record.dist_t1, record.dist_t2, record.dist_t3)
        )
        if has_distance or week_start not in last_by_week:
            last_by_week[week_start] = record
    return (
        sum((record.dist_t1 or 0) for record in last_by_week.values()),
        sum((record.dist_t2 or 0) for record in last_by_week.values()),
        sum((record.dist_t3 or 0) for record in last_by_week.values()),
    )


def get_period_dist_bonus(
    records: Iterable[DailyRecord], *, on: date | None = None
) -> Decimal:
    """``on`` picks the rates; it defaults to the first day of ``records``."""
    records = list(records)
    return calcular_dist_bonus(
        *get_weekly_cumulative_distance_totals(records),
        on=on or _first_day(records),
    )


def get_period_pedidos_reto(records: Iterable[DailyRecord]) -> int:
    materialized = list(records)
    dist_t1, dist_t2, dist_t3 = get_weekly_cumulative_distance_totals(materialized)
    return calcular_pedidos_reto(
        sum(record.total_pedidos for record in materialized), dist_t1, dist_t2, dist_t3
    )
