from datetime import date
from decimal import Decimal

import pytest_asyncio

from nomina.core.services import (
    get_premio_ranking_mes,
    get_premio_ranking_periodo,
    get_reto_semanal_periodo,
    get_reto_semanal_mes,
    save_monthly_ranking,
    save_weekly_bonus,
)


@pytest_asyncio.fixture
def user(user_factory):
    return user_factory("bonus_test_user")


def test_save_weekly_bonus_and_retrieve(user):
    semana = date(2099, 5, 6)
    bonus = save_weekly_bonus(
        user.id, semana, tier=110, importe=Decimal("150.00"), realizados=115
    )

    assert bonus.user_id == user.id
    assert bonus.semana_inicio == semana
    assert bonus.tier == 110
    assert bonus.bonus_importe == Decimal("150.00")
    assert bonus.logrado is True
    assert bonus.realizados == 115


def test_save_weekly_bonus_upsert_updates(user):
    semana = date(2099, 5, 13)
    save_weekly_bonus(user.id, semana, tier=90, importe=Decimal("100.00"))
    updated = save_weekly_bonus(user.id, semana, tier=110, importe=Decimal("150.00"))

    assert updated.tier == 110
    assert updated.bonus_importe == Decimal("150.00")


def test_get_reto_semanal_mes_sums_within_month(user):
    save_weekly_bonus(user.id, date(2099, 6, 2), tier=90, importe=Decimal("100.00"))
    save_weekly_bonus(user.id, date(2099, 6, 9), tier=110, importe=Decimal("150.00"))

    total = get_reto_semanal_mes(user.id, 2099, 6)

    assert total == Decimal("250.00")


def test_get_reto_semanal_mes_excludes_other_months(user):
    save_weekly_bonus(user.id, date(2099, 7, 7), tier=90, importe=Decimal("100.00"))
    save_weekly_bonus(user.id, date(2099, 8, 4), tier=90, importe=Decimal("100.00"))

    total = get_reto_semanal_mes(user.id, 2099, 7)

    assert total == Decimal("100.00")


def test_get_reto_semanal_mes_no_records_returns_zero(user):
    total = get_reto_semanal_mes(user.id, 2099, 9)

    assert total == Decimal("0")


def test_get_reto_semanal_mes_december_boundary(user):
    save_weekly_bonus(user.id, date(2099, 12, 21), tier=110, importe=Decimal("150.00"))
    # Week ending in January of next year must NOT be included
    save_weekly_bonus(user.id, date(2099, 12, 28), tier=90, importe=Decimal("100.00"))

    total = get_reto_semanal_mes(user.id, 2099, 12)

    assert total == Decimal("150.00")


def test_get_reto_semanal_mes_assigns_week_to_month_where_it_ends(user):
    # Week 36 starts in August but ends on 2026-09-06: paid in September.
    save_weekly_bonus(user.id, date(2026, 8, 31), tier=110, importe=Decimal("125.00"))
    save_weekly_bonus(user.id, date(2026, 9, 21), tier=110, importe=Decimal("150.00"))
    # Week 40 starts in September but ends on 2026-10-04: paid in October.
    save_weekly_bonus(user.id, date(2026, 9, 28), tier=110, importe=Decimal("150.00"))

    assert get_reto_semanal_mes(user.id, 2026, 8) == Decimal("0")
    assert get_reto_semanal_mes(user.id, 2026, 9) == Decimal("275.00")
    assert get_reto_semanal_mes(user.id, 2026, 10) == Decimal("150.00")


def test_get_reto_semanal_periodo_assigns_week_to_period_where_it_ends(user):
    save_weekly_bonus(user.id, date(2026, 8, 31), tier=110, importe=Decimal("125.00"))
    save_weekly_bonus(user.id, date(2026, 9, 28), tier=110, importe=Decimal("150.00"))

    total = get_reto_semanal_periodo(user.id, date(2026, 9, 1), date(2026, 9, 30))

    assert total == Decimal("125.00")


def test_get_reto_semanal_periodo_sums_only_week_starts_inside_range(user):
    save_weekly_bonus(user.id, date(2099, 4, 13), tier=90, importe=Decimal("100.00"))
    save_weekly_bonus(user.id, date(2099, 4, 20), tier=110, importe=Decimal("150.00"))
    save_weekly_bonus(user.id, date(2099, 4, 27), tier=90, importe=Decimal("100.00"))
    save_weekly_bonus(user.id, date(2099, 5, 4), tier=90, importe=Decimal("100.00"))

    total = get_reto_semanal_periodo(user.id, date(2099, 4, 20), date(2099, 5, 3))

    assert total == Decimal("250.00")


def test_save_monthly_ranking_and_retrieve(user):
    anio_mes = date(2099, 5, 1)
    ranking = save_monthly_ranking(
        user.id, anio_mes, puesto=1, premio=Decimal("100.00")
    )

    assert ranking.user_id == user.id
    assert ranking.anio_mes == anio_mes
    assert ranking.puesto == 1
    assert ranking.premio == Decimal("100.00")


def test_save_monthly_ranking_upsert_updates(user):
    anio_mes = date(2099, 10, 1)
    save_monthly_ranking(user.id, anio_mes, puesto=3, premio=Decimal("25.00"))
    updated = save_monthly_ranking(user.id, anio_mes, puesto=2, premio=Decimal("50.00"))

    assert updated.puesto == 2
    assert updated.premio == Decimal("50.00")


def test_get_premio_ranking_mes_found(user):
    anio_mes = date(2099, 11, 1)
    save_monthly_ranking(user.id, anio_mes, puesto=2, premio=Decimal("50.00"))

    premio = get_premio_ranking_mes(user.id, 2099, 11)

    assert premio == Decimal("50.00")


def test_get_premio_ranking_mes_no_record_returns_zero(user):
    premio = get_premio_ranking_mes(user.id, 2099, 4)

    assert premio == Decimal("0")


def test_get_premio_ranking_mes_different_months_isolated(user):
    save_monthly_ranking(user.id, date(2099, 1, 1), puesto=1, premio=Decimal("100.00"))
    save_monthly_ranking(user.id, date(2099, 2, 1), puesto=3, premio=Decimal("25.00"))

    assert get_premio_ranking_mes(user.id, 2099, 1) == Decimal("100.00")
    assert get_premio_ranking_mes(user.id, 2099, 2) == Decimal("25.00")
    assert get_premio_ranking_mes(user.id, 2099, 3) == Decimal("0")


def test_get_premio_ranking_periodo_excludes_arbitrary_cross_month_range(user):
    save_monthly_ranking(user.id, date(2099, 4, 1), puesto=1, premio=Decimal("100.00"))

    premio = get_premio_ranking_periodo(user.id, date(2099, 4, 20), date(2099, 5, 3))

    assert premio == Decimal("0")


def test_get_premio_ranking_periodo_includes_full_single_month(user):
    save_monthly_ranking(user.id, date(2099, 3, 1), puesto=2, premio=Decimal("50.00"))

    premio = get_premio_ranking_periodo(user.id, date(2099, 3, 1), date(2099, 3, 31))

    assert premio == Decimal("50.00")
