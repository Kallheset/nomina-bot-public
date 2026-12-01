"""Payroll rates are looked up by date so a new rate never rewrites past periods."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from nomina.core.services import constants, math
from nomina.core.services.constants import RATE_SCHEDULE, rates_for

RATES_2026 = RATE_SCHEDULE[0][1]
RATES_2027 = replace(
    RATES_2026,
    tarifa_simple=Decimal("2.50"),
    tarifa_agrupado=Decimal("3.70"),
    tarifa_dist_t1=Decimal("1.10"),
    vehiculo=Decimal("180.00"),
    ss_rate=Decimal("0.0660"),
    minimo_garantizado_37h=Decimal("1500.00"),
    ranking_premios={1: Decimal("120.00")},
    reto_tiers=((120, Decimal("200.00")),),
)


@pytest.fixture
def schedule_with_2027(monkeypatch):
    monkeypatch.setattr(
        constants,
        "RATE_SCHEDULE",
        ((date(2026, 1, 1), RATES_2026), (date(2027, 1, 1), RATES_2027)),
    )


def _record(fecha, total=10, agrupados="2", propinas="0", dist=(0, 0, 0)):
    agrupados = Decimal(agrupados)
    return SimpleNamespace(
        fecha=fecha,
        total_pedidos=total,
        agrupados=agrupados,
        simples=Decimal(total) - 2 * agrupados,
        propinas=Decimal(propinas),
        dist_t1=dist[0],
        dist_t2=dist[1],
        dist_t3=dist[2],
    )


def test_current_rates_match_the_2026_payslip():
    assert RATE_SCHEDULE[0][0] == date(2026, 1, 1)
    assert RATES_2026.tarifa_simple == Decimal("2.35")
    assert RATES_2026.tarifa_agrupado == Decimal("3.52")
    assert RATES_2026.vehiculo == Decimal("175.00")
    assert RATES_2026.ss_rate == Decimal("0.0650")
    assert RATES_2026.irpf_rate == Decimal("0.05")
    assert constants.VEHICULO == RATES_2026.vehiculo
    assert constants.SS_RATE == RATES_2026.ss_rate


def test_rates_for_picks_the_entry_in_force_on_the_day(schedule_with_2027):
    assert rates_for(date(2026, 12, 31)) is RATES_2026
    assert rates_for(date(2027, 1, 1)) is RATES_2027
    assert rates_for(date(2027, 6, 15)) is RATES_2027


def test_days_before_the_first_entry_use_the_first_entry(schedule_with_2027):
    assert rates_for(date(2025, 6, 1)) is RATES_2026


def test_rates_for_without_a_day_uses_today(schedule_with_2027, monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2027, 3, 1)

    monkeypatch.setattr(constants, "date", FixedDate)
    assert rates_for() is RATES_2027


def test_schedule_entries_start_on_the_first_of_a_month_in_order():
    starts = [start for start, _ in RATE_SCHEDULE]
    assert starts == sorted(starts)
    assert len(set(starts)) == len(starts)
    # Payroll periods never cross a month, so a period's first day decides.
    assert all(start.day == 1 for start in starts)


def test_calculations_use_the_rates_of_the_given_day(schedule_with_2027):
    day_2026, day_2027 = date(2026, 12, 1), date(2027, 1, 1)

    assert math.calcular_bruto(Decimal("10"), Decimal("2"), on=day_2026) == (
        Decimal("10") * Decimal("2.35") + 2 * Decimal("3.52") + Decimal("175.00")
    )
    assert math.calcular_bruto(Decimal("10"), Decimal("2"), on=day_2027) == (
        Decimal("10") * Decimal("2.50") + 2 * Decimal("3.70") + Decimal("180.00")
    )
    assert math.calcular_retenciones(
        Decimal("1000"), Decimal("0"), Decimal("0"), on=day_2027
    ) == Decimal("116.00")
    assert math.calcular_dist_bonus(1, 0, 0, on=day_2027) == Decimal("1.10")
    assert math.calcular_premio_ranking(1, on=day_2027) == Decimal("120.00")
    assert math.calcular_reto_semanal(120, on=day_2027) == (120, Decimal("200.00"))
    assert math.calcular_ajuste_minimo(
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
        dias_trabajados=30,
        on=day_2027,
    ) == Decimal("1500.00")
    assert math.pedidos_para_siguiente_reto(100, on=day_2027) == {120: 20}


def test_summaries_take_the_rates_from_their_records(schedule_with_2027):
    records_2026 = [_record(date(2026, 12, 7), dist=(1, 0, 0))]
    records_2027 = [_record(date(2027, 1, 4), dist=(1, 0, 0))]

    totals_2026 = math.summarize_payroll_records(records_2026)
    totals_2027 = math.summarize_payroll_records(records_2027)

    assert totals_2026.bruto_pedidos == Decimal("6") * Decimal("2.35") + 2 * Decimal(
        "3.52"
    ) + Decimal("1.00")
    assert totals_2027.bruto_pedidos == Decimal("6") * Decimal("2.50") + 2 * Decimal(
        "3.70"
    ) + Decimal("1.10")
    assert math.get_period_dist_bonus(records_2027) == Decimal("1.10")


def test_payment_period_summary_uses_the_rates_of_its_period(
    schedule_with_2027, monkeypatch
):
    from nomina.core.services import payments

    monkeypatch.setattr(payments, "get_periodo", lambda *_: [_record(date(2027, 1, 4))])
    monkeypatch.setattr(payments, "_get_reto_periodo", lambda *_: Decimal("0"))

    summary = payments._summarize_period(1, date(2027, 1, 1), date(2027, 1, 15))

    assert summary.bruto_pedidos == Decimal("6") * Decimal("2.50") + 2 * Decimal("3.70")


def test_bot_messages_show_the_rates_of_their_dates(schedule_with_2027):
    from nomina.bot import messages

    text = messages.msg_dia(_record(date(2027, 1, 4)), date(2027, 1, 4))
    assert "× 2,50 €" in text
    assert "× 3,70 €" in text

    old = messages.msg_dia(_record(date(2026, 12, 7)), date(2026, 12, 7))
    assert "× 2,35 €" in old
    assert "× 3,52 €" in old

    nomina = messages.msg_nomina(
        date(2027, 1, 1),
        date(2027, 1, 31),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
    )
    assert "180,00" in nomina
