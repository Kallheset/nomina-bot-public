from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class PayrollRates:
    """Rates and amounts that FLiiTS or the payslip may change over time."""

    tarifa_simple: Decimal
    tarifa_agrupado: Decimal
    tarifa_dist_t1: Decimal
    tarifa_dist_t2: Decimal
    tarifa_dist_t3: Decimal
    # "Gastos locomoción" on the payslip; fixed monthly amount.
    vehiculo: Decimal
    reto_tiers: tuple[tuple[int, Decimal], ...]
    minimo_garantizado_37h: Decimal
    ranking_premios: Mapping[int, Decimal]
    irpf_rate: Decimal
    # Worker SS: contingencias comunes 4.70 + MEI 0.15 + FP 0.10 + desempleo 1.55.
    ss_rate: Decimal


RATES_2026 = PayrollRates(
    tarifa_simple=Decimal("2.35"),
    tarifa_agrupado=Decimal("3.52"),
    tarifa_dist_t1=Decimal("1.00"),
    tarifa_dist_t2=Decimal("2.00"),
    tarifa_dist_t3=Decimal("3.00"),
    vehiculo=Decimal("175.00"),
    reto_tiers=(
        (110, Decimal("150.00")),
        (100, Decimal("100.00")),
        (90, Decimal("100.00")),
    ),
    minimo_garantizado_37h=Decimal("1400.88"),
    ranking_premios=MappingProxyType(
        {
            1: Decimal("100.00"),
            2: Decimal("50.00"),
            3: Decimal("25.00"),
        }
    ),
    irpf_rate=Decimal("0.05"),
    ss_rate=Decimal("0.0650"),
)

# Each entry applies from its date until the next one. To change a rate, add a
# new entry starting on the first day of a month (anticipo and nómina periods
# never cross a month) instead of editing an old one, so past periods keep their
# own rates. Weekly summaries do cross months: they use the rates of their first
# loaded day, so a week straddling a change is only an estimate.
RATE_SCHEDULE: tuple[tuple[date, PayrollRates], ...] = ((date(2026, 1, 1), RATES_2026),)


def rates_for(day: date | None = None) -> PayrollRates:
    """Rates in force on ``day`` (today when omitted).

    Days before the first entry use the first entry: there is no older data.
    """
    day = day or date.today()
    current = RATE_SCHEDULE[0][1]
    for start, rates in RATE_SCHEDULE:
        if start > day:
            break
        current = rates
    return current


# The 2026 values, kept for callers and tests that predate the schedule.
TARIFA_SIMPLE = RATES_2026.tarifa_simple
TARIFA_AGRUPADO = RATES_2026.tarifa_agrupado
TARIFA_DIST_T1 = RATES_2026.tarifa_dist_t1
TARIFA_DIST_T2 = RATES_2026.tarifa_dist_t2
TARIFA_DIST_T3 = RATES_2026.tarifa_dist_t3
VEHICULO = RATES_2026.vehiculo
RETO_TIERS = list(RATES_2026.reto_tiers)
MINIMO_GARANTIZADO_37H = RATES_2026.minimo_garantizado_37h
RANKING_PREMIOS = dict(RATES_2026.ranking_premios)
IRPF_RATE = RATES_2026.irpf_rate
SS_RATE = RATES_2026.ss_rate
ALERTA_UMBRAL = 15

__all__ = [
    "ALERTA_UMBRAL",
    "IRPF_RATE",
    "MINIMO_GARANTIZADO_37H",
    "PayrollRates",
    "RANKING_PREMIOS",
    "RATES_2026",
    "RATE_SCHEDULE",
    "RETO_TIERS",
    "SS_RATE",
    "TARIFA_AGRUPADO",
    "TARIFA_DIST_T1",
    "TARIFA_DIST_T2",
    "TARIFA_DIST_T3",
    "TARIFA_SIMPLE",
    "VEHICULO",
    "rates_for",
]
