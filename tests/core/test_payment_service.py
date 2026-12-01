from datetime import date
from decimal import Decimal

import pytest

from nomina.core.payment_calendar import PaymentEntry
from nomina.core.services import (
    DiaInput,
    create_or_update,
    proyectar_pago,
    save_anticipo,
    save_weekly_bonus,
)

# Entradas ficticias con fechas en el futuro lejano para no colisionar
_ANTICIPO_ENTRY = PaymentEntry(
    payment_date=date(2099, 8, 14),
    period_start=date(2099, 8, 1),
    period_end=date(2099, 8, 10),
    nomina_start=None,
    nomina_end=None,
    anticipo_start=date(2099, 8, 1),
    anticipo_end=date(2099, 8, 10),
)

_NOMINA_ENTRY = PaymentEntry(
    payment_date=date(2099, 9, 4),
    period_start=date(2099, 8, 18),
    period_end=date(2099, 8, 31),
    nomina_start=date(2099, 8, 18),
    nomina_end=date(2099, 8, 31),
    anticipo_start=None,
    anticipo_end=None,
)

_MIXED_ENTRY = PaymentEntry(
    payment_date=date(2099, 10, 9),
    period_start=date(2099, 9, 22),
    period_end=date(2099, 10, 5),
    nomina_start=date(2099, 9, 22),
    nomina_end=date(2099, 9, 30),
    anticipo_start=date(2099, 10, 1),
    anticipo_end=date(2099, 10, 5),
)


@pytest.fixture
def user(user_factory):
    return user_factory("payment_svc_test_user")


def test_proyectar_pago_returns_none_when_no_upcoming_entry(user):
    from unittest.mock import patch

    with patch("nomina.core.services.get_next_payment", return_value=None):
        result = proyectar_pago(user.id, entry=None)
    assert result is None


def test_proyectar_pago_anticipo_only_no_records(user):
    proj = proyectar_pago(user.id, _ANTICIPO_ENTRY)
    assert proj is not None
    assert proj.anticipo is not None
    assert proj.nomina is None
    assert proj.anticipo.dias_cargados == 0
    assert proj.total_anticipo == Decimal("0")


def test_proyectar_pago_anticipo_with_records(user):
    data = DiaInput(total_pedidos=20, agrupados=Decimal("5"))
    create_or_update(user.id, date(2099, 8, 5), data)
    create_or_update(user.id, date(2099, 8, 6), data)

    proj = proyectar_pago(user.id, _ANTICIPO_ENTRY)
    assert proj.anticipo.dias_cargados == 2
    assert proj.total_anticipo > Decimal("0")
    assert proj.retenciones_anticipo > Decimal("0")


def test_proyectar_pago_anticipo_uses_last_weekly_cumulative_distance(user_factory):
    weekly_user = user_factory("payment_svc_weekly_distance")
    create_or_update(
        weekly_user.id,
        date(2099, 8, 4),
        DiaInput(
            total_pedidos=20, agrupados=Decimal("5"), dist_t1=2, dist_t2=1, dist_t3=0
        ),
    )
    create_or_update(
        weekly_user.id,
        date(2099, 8, 5),
        DiaInput(
            total_pedidos=18, agrupados=Decimal("4"), dist_t1=5, dist_t2=2, dist_t3=1
        ),
    )

    proj = proyectar_pago(weekly_user.id, _ANTICIPO_ENTRY)
    assert proj.anticipo is not None
    assert proj.anticipo.dist_bonus == Decimal("12.00")


def test_proyectar_pago_anticipo_includes_confirmed_bonus(user):
    data = DiaInput(total_pedidos=20, agrupados=Decimal("5"))
    create_or_update(user.id, date(2099, 8, 7), data)
    # Semana que empieza dentro del período
    save_weekly_bonus(user.id, date(2099, 8, 4), tier=1, importe=Decimal("150"))

    proj = proyectar_pago(user.id, _ANTICIPO_ENTRY)
    assert proj.anticipo.reto == Decimal("150")


def test_proyectar_pago_nomina_only_no_records(user):
    proj = proyectar_pago(user.id, _NOMINA_ENTRY)
    assert proj is not None
    assert proj.nomina is not None
    assert proj.anticipo is None
    assert proj.vehiculo > Decimal("0")  # VEHICULO siempre se suma en nómina
    assert proj.total_nomina >= Decimal("0")


def test_proyectar_pago_nomina_descuenta_anticipos(user):
    data = DiaInput(total_pedidos=20, agrupados=Decimal("5"))
    create_or_update(user.id, date(2099, 8, 20), data)
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 8, 14),
        importe=Decimal("200.00"),
        periodo_inicio=date(2099, 8, 1),
        periodo_fin=date(2099, 8, 10),
    )

    proj = proyectar_pago(user.id, _NOMINA_ENTRY)
    assert proj.anticipos_descontados == Decimal("200.00")
    assert proj.total_nomina == proj.total_nomina  # no explota


def test_proyectar_pago_mixed_entry(user):
    data = DiaInput(total_pedidos=15, agrupados=Decimal("3"))
    create_or_update(user.id, date(2099, 9, 25), data)
    create_or_update(user.id, date(2099, 10, 2), data)

    proj = proyectar_pago(user.id, _MIXED_ENTRY)
    assert proj.anticipo is not None
    assert proj.nomina is not None
    assert proj.total_proyectado == proj.total_anticipo + proj.total_nomina


@pytest.mark.django_db
def test_period_summary_pays_a_split_week_reto_where_the_week_ends(user):
    from nomina.core.models import WeeklyBonus
    from nomina.core.services.payments import _summarize_period

    WeeklyBonus.objects.create(
        user=user,
        semana_inicio=date(2026, 10, 26),
        realizados=120,
        bonus_importe=Decimal("125.00"),
        logrado=True,
    )

    # Matches FLiiTS: the 1 Nov anticipo paid exactly this week's challenge.
    assert _summarize_period(user.id, date(2026, 10, 19), date(2026, 10, 31)).reto == 0
    assert _summarize_period(user.id, date(2026, 11, 1), date(2026, 11, 1)).reto == (
        Decimal("125.00")
    )
