from datetime import date
from decimal import Decimal

import pytest

from nomina.core.models import NominaRecord
from nomina.core.services import (
    DiaInput,
    PeriodLockedError,
    close_payroll_period,
    create_or_update,
    delete_by_fecha,
    save_anticipo,
    is_date_locked,
    update_distancia,
)


@pytest.mark.django_db
def test_close_payroll_period_records_audit_lock(user_factory):
    user = user_factory("period_lock")

    lock = close_payroll_period(
        user.id,
        date(2099, 5, 1),
        date(2099, 5, 15),
        source="dashboard",
        notes="May first half reviewed",
    )

    saved = NominaRecord.objects.get(id=lock.id)
    assert saved.tipo == "period_lock"
    assert saved.estado == "closed"
    assert saved.source == "dashboard"
    assert saved.periodo_inicio == date(2099, 5, 1)
    assert saved.periodo_fin == date(2099, 5, 15)
    assert saved.notes == "May first half reviewed"


@pytest.mark.django_db
def test_is_date_locked_only_matches_same_user_and_closed_range(user_factory):
    user = user_factory("locked_user")
    other = user_factory("unlocked_user")
    close_payroll_period(user.id, date(2099, 5, 1), date(2099, 5, 15))

    assert is_date_locked(user.id, date(2099, 5, 1)) is True
    assert is_date_locked(user.id, date(2099, 5, 15)) is True
    assert is_date_locked(user.id, date(2099, 5, 16)) is False
    assert is_date_locked(other.id, date(2099, 5, 10)) is False


@pytest.mark.django_db
def test_daily_record_mutations_are_blocked_inside_closed_period(user_factory):
    user = user_factory("locked_mutations")
    unlocked_day = date(2099, 5, 16)
    create_or_update(
        user.id,
        unlocked_day,
        DiaInput(total_pedidos=10, agrupados=Decimal("2")),
    )
    close_payroll_period(user.id, date(2099, 5, 1), date(2099, 5, 15))

    with pytest.raises(PeriodLockedError):
        create_or_update(
            user.id,
            date(2099, 5, 10),
            DiaInput(total_pedidos=12, agrupados=Decimal("3")),
        )

    with pytest.raises(PeriodLockedError):
        update_distancia(user.id, date(2099, 5, 10), 1, 2, 3)

    with pytest.raises(PeriodLockedError):
        delete_by_fecha(user.id, date(2099, 5, 10))

    assert (
        create_or_update(
            user.id,
            unlocked_day,
            DiaInput(total_pedidos=11, agrupados=Decimal("2")),
        ).total_pedidos
        == 11
    )


@pytest.mark.django_db
def test_anticipo_lock_validation_is_translated_to_period_locked_error(user_factory):
    user = user_factory("period_lock_service_anticipo_range")
    close_payroll_period(user.id, date(2099, 5, 1), date(2099, 5, 15))

    with pytest.raises(PeriodLockedError):
        save_anticipo(
            user.id,
            fecha_cobro=date(2099, 5, 16),
            importe=Decimal("100.00"),
            periodo_inicio=date(2099, 5, 10),
            periodo_fin=date(2099, 5, 20),
        )
