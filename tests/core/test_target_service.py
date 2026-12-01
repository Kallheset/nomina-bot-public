from datetime import date
from decimal import Decimal

import pytest

from nomina.core.services import (
    get_weekly_target,
    save_weekly_target,
    target_to_tiers,
)

_SEMANA = date(2099, 7, 7)  # lunes


@pytest.fixture
def user(user_factory):
    return user_factory("target_test_user")


def test_get_weekly_target_returns_none_when_missing(user):
    result = get_weekly_target(user.id, _SEMANA)
    assert result is None


def test_save_weekly_target_creates_record(user):
    target = save_weekly_target(
        user.id,
        _SEMANA,
        tier1_pedidos=125,
        tier2_pedidos=110,
        tier3_pedidos=95,
        tier1_premio=Decimal("150"),
        tier2_premio=Decimal("125"),
        tier3_premio=Decimal("100"),
    )
    assert target.tier1_pedidos == 125
    assert target.tier2_premio == Decimal("125")


def test_save_weekly_target_upserts_on_conflict(user):
    semana = date(2099, 7, 14)
    save_weekly_target(
        user.id,
        semana,
        tier1_pedidos=100,
        tier2_pedidos=80,
        tier3_pedidos=60,
        tier1_premio=Decimal("100"),
        tier2_premio=Decimal("80"),
        tier3_premio=Decimal("60"),
    )
    updated = save_weekly_target(
        user.id,
        semana,
        tier1_pedidos=130,
        tier2_pedidos=115,
        tier3_pedidos=100,
        tier1_premio=Decimal("160"),
        tier2_premio=Decimal("135"),
        tier3_premio=Decimal("110"),
    )
    assert updated.tier1_pedidos == 130
    assert updated.tier1_premio == Decimal("160")


def test_get_weekly_target_returns_saved_record(user):
    semana = date(2099, 7, 21)
    save_weekly_target(
        user.id,
        semana,
        tier1_pedidos=120,
        tier2_pedidos=100,
        tier3_pedidos=80,
        tier1_premio=Decimal("150"),
        tier2_premio=Decimal("120"),
        tier3_premio=Decimal("90"),
    )
    result = get_weekly_target(user.id, semana)
    assert result is not None
    assert result.tier3_pedidos == 80


def test_target_to_tiers_returns_descending_order(user):
    semana = date(2099, 7, 28)
    target = save_weekly_target(
        user.id,
        semana,
        tier1_pedidos=125,
        tier2_pedidos=110,
        tier3_pedidos=95,
        tier1_premio=Decimal("150"),
        tier2_premio=Decimal("125"),
        tier3_premio=Decimal("100"),
    )
    tiers = target_to_tiers(target)
    assert len(tiers) == 3
    assert tiers[0] == (125, Decimal("150"))
    assert tiers[1] == (110, Decimal("125"))
    assert tiers[2] == (95, Decimal("100"))
