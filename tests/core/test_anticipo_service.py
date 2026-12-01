from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.db import IntegrityError, connection, transaction

from nomina.core import services
from nomina.core.services import get_anticipos_mes, save_anticipo


@pytest.fixture
def user(user_factory):
    return user_factory("anticipo_test_user")


def test_save_anticipo_creates_record(user):
    anticipo = save_anticipo(
        user.id,
        fecha_cobro=date(2099, 3, 6),
        importe=Decimal("287.59"),
        periodo_inicio=date(2099, 2, 17),
        periodo_fin=date(2099, 3, 2),
    )
    assert anticipo.id is not None
    assert anticipo.importe == Decimal("287.59")
    assert anticipo.periodo_inicio == date(2099, 2, 17)


def test_save_anticipo_with_notas(user):
    anticipo = save_anticipo(
        user.id,
        fecha_cobro=date(2099, 3, 20),
        importe=Decimal("300.00"),
        periodo_inicio=date(2099, 3, 3),
        periodo_fin=date(2099, 3, 16),
        notas="incluye extra distancia",
    )
    assert anticipo.notas == "incluye extra distancia"


@pytest.mark.django_db
def test_save_anticipo_runs_create_inside_atomic_transaction(monkeypatch):
    observed = []

    def fake_create(**kwargs):
        observed.append(connection.in_atomic_block)
        return SimpleNamespace(**kwargs)

    monkeypatch.setattr(services.Anticipo.objects, "create", fake_create)

    anticipo = save_anticipo(
        1,
        fecha_cobro=date(2099, 3, 6),
        importe=Decimal("287.59"),
        periodo_inicio=date(2099, 2, 17),
        periodo_fin=date(2099, 3, 2),
    )

    assert anticipo.importe == Decimal("287.59")
    assert observed == [True]


def test_save_anticipo_rejects_duplicate_user_and_fecha_cobro(user):
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 7, 4),
        importe=Decimal("287.59"),
        periodo_inicio=date(2099, 6, 17),
        periodo_fin=date(2099, 6, 30),
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        save_anticipo(
            user.id,
            fecha_cobro=date(2099, 7, 4),
            importe=Decimal("300.00"),
            periodo_inicio=date(2099, 7, 1),
            periodo_fin=date(2099, 7, 14),
        )


def test_get_anticipos_mes_returns_empty_when_none(user):
    result = get_anticipos_mes(user.id, 2099, 12)
    assert result == []


def test_get_anticipos_mes_returns_only_matching_month(user):
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 4, 10),
        importe=Decimal("250.00"),
        periodo_inicio=date(2099, 3, 24),
        periodo_fin=date(2099, 4, 6),
    )
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 4, 24),
        importe=Decimal("260.00"),
        periodo_inicio=date(2099, 4, 7),
        periodo_fin=date(2099, 4, 20),
    )
    # este cae en mayo, no debe aparecer
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 5, 8),
        importe=Decimal("270.00"),
        periodo_inicio=date(2099, 4, 21),
        periodo_fin=date(2099, 5, 4),
    )

    result = get_anticipos_mes(user.id, 2099, 4)
    assert len(result) == 2
    assert all(a.fecha_cobro.month == 4 for a in result)


def test_get_anticipos_mes_ordered_by_fecha_cobro(user):
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 6, 19),
        importe=Decimal("200.00"),
        periodo_inicio=date(2099, 6, 2),
        periodo_fin=date(2099, 6, 15),
    )
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 6, 5),
        importe=Decimal("190.00"),
        periodo_inicio=date(2099, 5, 19),
        periodo_fin=date(2099, 6, 1),
    )

    result = get_anticipos_mes(user.id, 2099, 6)
    assert result[0].fecha_cobro < result[1].fecha_cobro
