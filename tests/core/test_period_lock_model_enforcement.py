from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from nomina.core.models import (
    Anticipo,
    DailyRecord,
    MonthlyRanking,
    NominaRecord,
    WeeklyBonus,
    WeeklyTarget,
)
from nomina.core.period_locks import (
    clear_period_lock_cache,
    is_period_locked,
)


LOCK_START = date(2099, 10, 1)
LOCK_END = date(2099, 10, 15)
LOCKED_DAY = date(2099, 10, 10)
UNLOCKED_DAY = date(2099, 10, 20)
UNLOCKED_MONTH = date(2099, 11, 1)


@pytest.fixture(autouse=True)
def clear_period_lock_cache_between_tests():
    clear_period_lock_cache()
    yield
    clear_period_lock_cache()


def create_lock(user, start=LOCK_START, end=LOCK_END):
    return NominaRecord.objects.create(
        user=user,
        periodo_inicio=start,
        periodo_fin=end,
        tipo="period_lock",
        estado="closed",
    )


def make_daily_record(user, fecha=LOCKED_DAY, total_pedidos=10):
    return DailyRecord(
        user=user,
        fecha=fecha,
        total_pedidos=total_pedidos,
        agrupados=Decimal("2"),
        simples=Decimal("6"),
    )


def make_anticipo(user, fecha_cobro=LOCKED_DAY, importe=Decimal("100.00")):
    return Anticipo(
        user=user,
        fecha_cobro=fecha_cobro,
        importe=importe,
        periodo_inicio=date(2099, 10, 1),
        periodo_fin=date(2099, 10, 15),
    )


def make_unlocked_anticipo(user, fecha_cobro=UNLOCKED_DAY):
    return Anticipo(
        user=user,
        fecha_cobro=fecha_cobro,
        importe=Decimal("100.00"),
        periodo_inicio=date(2099, 10, 20),
        periodo_fin=date(2099, 10, 25),
    )


def make_weekly_target(user, semana_inicio=LOCKED_DAY):
    return WeeklyTarget(
        user=user,
        semana_inicio=semana_inicio,
        tier1_pedidos=90,
        tier2_pedidos=110,
        tier3_pedidos=130,
        tier1_premio=Decimal("100.00"),
        tier2_premio=Decimal("150.00"),
        tier3_premio=Decimal("200.00"),
    )


def make_weekly_bonus(user, semana_inicio=LOCKED_DAY, realizados=100):
    return WeeklyBonus(
        user=user,
        semana_inicio=semana_inicio,
        realizados=realizados,
        tier=90,
        bonus_importe=Decimal("100.00"),
        logrado=True,
    )


def make_monthly_ranking(user, anio_mes=date(2099, 10, 1)):
    return MonthlyRanking(
        user=user,
        anio_mes=anio_mes,
        puesto=1,
        premio=Decimal("50.00"),
    )


@pytest.mark.django_db
def test_is_period_locked_matches_same_user_closed_overlap_and_caches_queries(
    user_factory, django_assert_num_queries
):
    user = user_factory("period_lock_model_cache")
    other_user = user_factory("period_lock_model_cache_other")
    create_lock(user)
    NominaRecord.objects.create(
        user=other_user,
        periodo_inicio=LOCK_START,
        periodo_fin=LOCK_END,
        tipo="period_lock",
        estado="draft",
    )

    with django_assert_num_queries(1):
        assert is_period_locked(user.id, LOCKED_DAY) is True
    with django_assert_num_queries(0):
        assert is_period_locked(user.id, LOCKED_DAY) is True

    assert is_period_locked(user.id, UNLOCKED_DAY) is False
    assert is_period_locked(other_user.id, LOCKED_DAY) is False


@pytest.mark.django_db
def test_locks_module_exposes_period_lock_checker(user_factory):
    from nomina.core.locks import is_period_locked as is_locked_from_task_module

    user = user_factory("period_lock_locks_module")
    create_lock(user)

    assert is_locked_from_task_module(user.id, LOCKED_DAY) is True
    assert is_locked_from_task_module(user.id, UNLOCKED_DAY) is False


@pytest.mark.django_db
def test_is_period_locked_returns_false_for_missing_user_or_date(
    user_factory, django_assert_num_queries
):
    user = user_factory("period_lock_invalid_date")
    create_lock(user)

    with django_assert_num_queries(0):
        assert is_period_locked(user.id, None) is False
        assert is_period_locked(None, LOCKED_DAY) is False


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("instance_factory", "expected_date"),
    [
        (make_daily_record, LOCKED_DAY),
        (make_anticipo, LOCKED_DAY),
        (make_weekly_target, LOCKED_DAY),
        (make_weekly_bonus, LOCKED_DAY),
        (make_monthly_ranking, date(2099, 10, 1)),
    ],
)
def test_get_period_lock_date_resolves_model_specific_date_fields(
    user_factory, instance_factory, expected_date
):
    user = user_factory("period_lock_date_mapping")

    assert instance_factory(user).get_period_lock_date() == expected_date


@pytest.mark.django_db
def test_clean_and_save_reject_daily_record_inside_locked_period(user_factory):
    user = user_factory("period_lock_daily_save")
    create_lock(user)
    record = make_daily_record(user)

    with pytest.raises(ValidationError):
        record.full_clean()
    with pytest.raises(ValidationError):
        record.save()

    assert DailyRecord.objects.filter(user=user, fecha=LOCKED_DAY).exists() is False


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("instance_factory", "unlocked_date"),
    [
        (make_daily_record, UNLOCKED_DAY),
        (make_unlocked_anticipo, UNLOCKED_DAY),
        (make_weekly_target, UNLOCKED_DAY),
        (make_weekly_bonus, UNLOCKED_DAY),
        (make_monthly_ranking, UNLOCKED_MONTH),
    ],
)
def test_save_allows_protected_models_outside_locked_period(
    user_factory, instance_factory, unlocked_date
):
    user = user_factory("period_lock_unlocked_save")
    create_lock(user)
    instance = instance_factory(user, unlocked_date)

    instance.full_clean()
    instance.save()

    assert instance.pk is not None


@pytest.mark.django_db
def test_weekly_target_rejects_when_week_overlaps_locked_period(user_factory):
    user = user_factory("period_lock_weekly_range")
    create_lock(user, start=date(2099, 10, 10), end=date(2099, 10, 12))
    target = make_weekly_target(user, semana_inicio=date(2099, 10, 6))

    with pytest.raises(ValidationError):
        target.full_clean()


@pytest.mark.django_db
def test_anticipo_rejects_when_effective_period_overlaps_locked_period(user_factory):
    user = user_factory("period_lock_anticipo_range")
    create_lock(user, start=date(2099, 10, 10), end=date(2099, 10, 12))
    anticipo = make_anticipo(user, fecha_cobro=UNLOCKED_DAY)

    with pytest.raises(ValidationError):
        anticipo.full_clean()


@pytest.mark.django_db
def test_update_rejects_existing_daily_record_inside_locked_period(user_factory):
    user = user_factory("period_lock_daily_update")
    record = make_daily_record(user)
    record.save()
    create_lock(user)

    record.total_pedidos = 12
    with pytest.raises(ValidationError):
        record.save()

    record.refresh_from_db()
    assert record.total_pedidos == 10


@pytest.mark.django_db
def test_state_mutation_bypass_is_prevented(user_factory):
    user = user_factory("period_lock_mutation")
    record = make_daily_record(user, fecha=LOCKED_DAY)
    record.save()
    create_lock(user)

    # Try to change the date to an unlocked day, escaping the lock
    record.fecha = UNLOCKED_DAY
    with pytest.raises(ValidationError):
        record.save()

    record.refresh_from_db()
    assert record.fecha == LOCKED_DAY


@pytest.mark.django_db(transaction=True)
def test_single_delete_rejects_anticipo_inside_locked_period(user_factory):
    user = user_factory("period_lock_anticipo_delete")
    anticipo = make_anticipo(user)
    anticipo.save()
    create_lock(user)

    with pytest.raises(ValidationError):
        anticipo.delete()

    assert Anticipo.objects.filter(pk=anticipo.pk).exists() is True


@pytest.mark.django_db(transaction=True)
def test_queryset_delete_rejects_weekly_bonus_inside_locked_period(user_factory):
    user = user_factory("period_lock_weekly_bonus_bulk_delete")
    locked_bonus = make_weekly_bonus(user)
    locked_bonus.save()
    unlocked_bonus = make_weekly_bonus(user, semana_inicio=UNLOCKED_DAY, realizados=80)
    unlocked_bonus.save()
    create_lock(user)

    with pytest.raises(ValidationError):
        WeeklyBonus.objects.filter(user=user).delete()

    assert WeeklyBonus.objects.filter(pk=locked_bonus.pk).exists() is True
    assert WeeklyBonus.objects.filter(pk=unlocked_bonus.pk).exists() is True


@pytest.mark.django_db(transaction=True)
def test_queryset_update_rejects_bulk_update_inside_locked_period(user_factory):
    user = user_factory("period_lock_bulk_update")
    record = make_daily_record(user)
    record.save()
    create_lock(user)

    with pytest.raises(ValidationError):
        DailyRecord.objects.filter(user=user).update(total_pedidos=999)

    record.refresh_from_db()
    assert record.total_pedidos == 10


@pytest.mark.django_db
def test_manager_bulk_create_uses_period_lockable_queryset(user_factory):
    user = user_factory("period_lock_manager_bulk_create")
    record = make_daily_record(user, fecha=UNLOCKED_DAY)

    with pytest.raises(ValidationError):
        DailyRecord.objects.bulk_create([record])


@pytest.mark.django_db
def test_state_mutation_bypass_is_prevented_on_user_transfer(user_factory):
    user_locked = user_factory("period_lock_mutation_owner_locked")
    user_unlocked = user_factory("period_lock_mutation_owner_unlocked")

    # Import here to avoid circular imports in the script string
    from nomina.core.models import DailyRecord, NominaRecord
    from datetime import date
    from decimal import Decimal

    LOCK_START = date(2099, 10, 1)
    LOCK_END = date(2099, 10, 15)
    LOCKED_DAY = date(2099, 10, 10)

    record = DailyRecord(
        user=user_locked,
        fecha=LOCKED_DAY,
        total_pedidos=10,
        agrupados=Decimal("2"),
        simples=Decimal("8"),
    )
    record.save()

    NominaRecord.objects.create(
        user=user_locked,
        periodo_inicio=LOCK_START,
        periodo_fin=LOCK_END,
        tipo="period_lock",
        estado="closed",
    )

    # Try to reassign to an unlocked user
    record.user = user_unlocked

    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        record.save()
