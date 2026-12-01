from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest_asyncio
import pytest
from django.db import connection

from nomina.core import services
from nomina.core.services import (
    DiaInput,
    _distribute,
    create_or_update,
    create_or_update_many,
    distribute_distancia_semanal,
    get_by_fecha,
    get_mes,
    get_period_dist_bonus,
    get_period_pedidos_reto,
    get_semana,
    get_weekly_cumulative_distance_totals,
    summarize_payroll_records,
)


@pytest_asyncio.fixture
def user(user_factory):
    return user_factory("daily_test_user")


def test_create_record(user):
    data = DiaInput(total_pedidos=20, agrupados=Decimal("4"), propinas=Decimal("5.00"))
    record = create_or_update(user.id, date(2099, 1, 1), data)

    assert record.total_pedidos == 20
    assert record.agrupados == Decimal("4")
    assert record.simples == Decimal("12")  # 20 − 2×4
    assert record.propinas == Decimal("5.00")


def test_upsert_updates_existing(user):
    fecha = date(2099, 1, 2)
    create_or_update(user.id, fecha, DiaInput(total_pedidos=10, agrupados=Decimal("2")))
    updated = create_or_update(
        user.id, fecha, DiaInput(total_pedidos=18, agrupados=Decimal("3"))
    )

    assert updated.total_pedidos == 18
    assert updated.simples == Decimal("12")  # 18 − 2×3


def test_upsert_preserves_dist_values(user):
    fecha = date(2099, 1, 15)
    create_or_update(
        user.id,
        fecha,
        DiaInput(
            total_pedidos=10, agrupados=Decimal("2"), dist_t1=5, dist_t2=3, dist_t3=1
        ),
    )
    updated = create_or_update(
        user.id,
        fecha,
        DiaInput(total_pedidos=18, agrupados=Decimal("4")),
    )

    assert updated.dist_t1 == 5
    assert updated.dist_t2 == 3
    assert updated.dist_t3 == 1


@pytest.mark.django_db
def test_create_or_update_runs_database_write_inside_atomic_transaction(monkeypatch):
    observed = []

    def fake_update_or_create(*args, **kwargs):
        observed.append(connection.in_atomic_block)
        return SimpleNamespace(dist_bonus=Decimal("0.00")), False

    monkeypatch.setattr(services, "ensure_date_unlocked", lambda user_id, fecha: None)
    monkeypatch.setattr(
        services.DailyRecord.objects, "update_or_create", fake_update_or_create
    )

    record = create_or_update(
        1,
        date(2099, 1, 20),
        DiaInput(total_pedidos=10, agrupados=Decimal("2")),
    )

    assert record.dist_bonus == Decimal("0.00")
    assert observed == [True]


@pytest.mark.django_db
def test_create_or_update_many_runs_batch_inside_one_atomic_transaction(monkeypatch):
    observed = []

    def fake_create_or_update(*args, **kwargs):
        observed.append(connection.in_atomic_block)
        return SimpleNamespace(total_pedidos=args[2].total_pedidos)

    monkeypatch.setattr(
        services.records, "get_locked_dates", lambda user_id, fechas: set()
    )
    monkeypatch.setattr(services.records, "create_or_update", fake_create_or_update)

    records = create_or_update_many(
        1,
        [
            (date(2099, 1, 21), DiaInput(total_pedidos=10, agrupados=Decimal("2"))),
            (date(2099, 1, 22), DiaInput(total_pedidos=12, agrupados=Decimal("3"))),
        ],
    )

    assert [record.total_pedidos for record in records] == [10, 12]
    assert observed == [True, True]


def test_create_or_update_many_preserves_existing_distance_values(user):
    fecha = date(2099, 1, 23)
    create_or_update(
        user.id,
        fecha,
        DiaInput(
            total_pedidos=10, agrupados=Decimal("2"), dist_t1=5, dist_t2=3, dist_t3=1
        ),
    )

    records = create_or_update_many(
        user.id,
        [(fecha, DiaInput(total_pedidos=18, agrupados=Decimal("4")))],
    )

    assert len(records) == 1
    assert records[0].total_pedidos == 18
    assert records[0].simples == Decimal("10")
    assert records[0].dist_t1 == 5
    assert records[0].dist_t2 == 3
    assert records[0].dist_t3 == 1


def test_create_or_update_many_rejects_locked_dates(user):
    services.close_payroll_period(
        user.id,
        date(2099, 1, 24),
        date(2099, 1, 25),
    )

    with pytest.raises(services.PeriodLockedError):
        create_or_update_many(
            user.id,
            [(date(2099, 1, 25), DiaInput(total_pedidos=18, agrupados=Decimal("4")))],
        )

    assert get_by_fecha(user.id, date(2099, 1, 25)) is None


def test_get_by_fecha_found(user):
    fecha = date(2099, 1, 3)
    create_or_update(user.id, fecha, DiaInput(total_pedidos=8, agrupados=Decimal("1")))

    record = get_by_fecha(user.id, fecha)

    assert record is not None
    assert record.total_pedidos == 8


def test_get_by_fecha_not_found(user):
    result = get_by_fecha(user.id, date(2099, 12, 31))
    assert result is None


def test_get_semana_returns_only_week(user):
    # semana: lunes 2099-02-03 → domingo 2099-02-09
    semana_inicio = date(2099, 2, 3)
    in_week = [date(2099, 2, 3), date(2099, 2, 5), date(2099, 2, 9)]
    out_of_week = [date(2099, 2, 2), date(2099, 2, 10)]

    for d in in_week + out_of_week:
        create_or_update(user.id, d, DiaInput(total_pedidos=5, agrupados=Decimal("1")))

    records = get_semana(user.id, semana_inicio)
    fechas = [r.fecha for r in records]

    assert sorted(fechas) == sorted(in_week)


def test_get_semana_empty(user):
    result = get_semana(user.id, date(2099, 6, 1))
    assert result == []


def test_get_mes_returns_only_month(user):
    # mes: marzo 2099
    in_march = [date(2099, 3, 1), date(2099, 3, 15), date(2099, 3, 31)]
    out_march = [date(2099, 2, 28), date(2099, 4, 1)]

    for d in in_march + out_march:
        create_or_update(user.id, d, DiaInput(total_pedidos=7, agrupados=Decimal("2")))

    records = get_mes(user.id, 2099, 3)
    fechas = [r.fecha for r in records]

    assert sorted(fechas) == sorted(in_march)


def test_dist_bonus_stored_in_db(user):
    data = DiaInput(
        total_pedidos=10,
        agrupados=Decimal("1"),
        dist_t1=5,
        dist_t2=3,
        dist_t3=2,
    )
    record = create_or_update(user.id, date(2099, 4, 2), data)

    # 5×1 + 3×2 + 2×3 = 5 + 6 + 6 = 17 €
    assert record.dist_bonus == Decimal("17.00")


def test_summarize_payroll_records_keeps_distance_bonus_single_count(user):
    record = create_or_update(
        user.id,
        date(2099, 1, 16),
        DiaInput(
            total_pedidos=10,
            agrupados=Decimal("2"),
            propinas=Decimal("3.00"),
            dist_t1=2,
            dist_t2=1,
            dist_t3=0,
        ),
    )

    summary = summarize_payroll_records(
        [record], reto_semanal=Decimal("5.00"), anticipos=Decimal("2.00")
    )

    assert summary.bruto_pedidos == Decimal("25.14")
    assert summary.dist_bonus == Decimal("4.00")
    assert summary.bruto_total == Decimal("33.14")
    assert summary.retenciones == Decimal("3.47")
    assert summary.neto == Decimal("27.67")


def test_distance_only_placeholder_days_are_not_worked_days(user):
    from nomina.core.services.payments import _summarize_period

    worked = create_or_update(
        user.id, date(2099, 1, 14), DiaInput(total_pedidos=10, agrupados=Decimal("2"))
    )
    # The FLiiTS sync stores a week's distance on a 0-order day when nothing
    # was worked that week; it must not count as a worked day.
    placeholder = create_or_update(
        user.id,
        date(2099, 1, 18),
        DiaInput(total_pedidos=0, agrupados=Decimal("0"), dist_t1=3),
    )

    summary = summarize_payroll_records([worked, placeholder])
    period = _summarize_period(user.id, date(2099, 1, 12), date(2099, 1, 18))

    assert summary.dias_cargados == 1
    assert summary.dist_bonus == Decimal("3.00")
    assert period.dias_cargados == 1


# ── _distribute (unit) ────────────────────────────────────────────────────────


def test_distribute_sums_to_total():
    result = _distribute(38, [25, 20, 15])
    assert sum(result) == 38


def test_distribute_proportional():
    # Días iguales → reparto igual
    result = _distribute(30, [10, 10, 10])
    assert result == [10, 10, 10]


def test_distribute_zero_total():
    result = _distribute(0, [10, 20, 15])
    assert result == [0, 0, 0]


def test_distribute_single_day():
    result = _distribute(18, [25])
    assert result == [18]


def test_distribute_remainder_goes_to_largest():
    # 7 entre [3, 1]: 7*3/4=5.25 → 5, 7*1/4=1.75 → 1, resto=1 → al de mayor fracción (1.75 > 0.25)
    result = _distribute(7, [3, 1])
    assert sum(result) == 7
    assert result[1] == 2  # el de mayor fracción recibe el extra


# ── acumulados semanales (integration) ────────────────────────────────────────


def test_distribute_distancia_semanal_no_records(user):
    semana = date(2099, 5, 6)  # lunes
    result = distribute_distancia_semanal(user.id, semana, 18, 17, 3)
    assert result == []


def test_distribute_distancia_semanal_updates_days(user):
    semana = date(2099, 5, 13)  # lunes
    create_or_update(
        user.id, date(2099, 5, 13), DiaInput(total_pedidos=25, agrupados=Decimal("5"))
    )
    create_or_update(
        user.id, date(2099, 5, 14), DiaInput(total_pedidos=20, agrupados=Decimal("4"))
    )
    create_or_update(
        user.id, date(2099, 5, 15), DiaInput(total_pedidos=15, agrupados=Decimal("3"))
    )

    records = distribute_distancia_semanal(user.id, semana, 18, 17, 3)

    assert len(records) == 3
    assert (
        records[0].dist_t1 == 0 and records[0].dist_t2 == 0 and records[0].dist_t3 == 0
    )
    assert (
        records[1].dist_t1 == 0 and records[1].dist_t2 == 0 and records[1].dist_t3 == 0
    )
    assert (
        records[2].dist_t1 == 18
        and records[2].dist_t2 == 17
        and records[2].dist_t3 == 3
    )


def test_distribute_distancia_semanal_all_zeros(user):
    semana = date(2099, 5, 20)
    create_or_update(
        user.id, date(2099, 5, 20), DiaInput(total_pedidos=20, agrupados=Decimal("4"))
    )

    records = distribute_distancia_semanal(user.id, semana, 0, 0, 0)
    assert all(r.dist_t1 == 0 and r.dist_t2 == 0 and r.dist_t3 == 0 for r in records)


def test_weekly_cumulative_helpers_use_last_record_per_week(user):
    create_or_update(
        user.id,
        date(2099, 5, 27),
        DiaInput(
            total_pedidos=20, agrupados=Decimal("4"), dist_t1=2, dist_t2=1, dist_t3=0
        ),
    )
    create_or_update(
        user.id,
        date(2099, 5, 28),
        DiaInput(
            total_pedidos=18, agrupados=Decimal("3"), dist_t1=5, dist_t2=2, dist_t3=1
        ),
    )
    create_or_update(
        user.id,
        date(2099, 6, 3),
        DiaInput(
            total_pedidos=22, agrupados=Decimal("4"), dist_t1=1, dist_t2=1, dist_t3=0
        ),
    )
    create_or_update(
        user.id,
        date(2099, 6, 5),
        DiaInput(
            total_pedidos=24, agrupados=Decimal("5"), dist_t1=4, dist_t2=3, dist_t3=2
        ),
    )

    records = get_mes(user.id, 2099, 6)
    may_tail = get_semana(user.id, date(2099, 5, 27))
    all_records = may_tail + records

    assert get_weekly_cumulative_distance_totals(all_records) == (9, 5, 3)
    assert get_period_dist_bonus(all_records) == Decimal("28.00")
    assert get_period_pedidos_reto(all_records) == 84 + 9 + 5 + 6


def test_weekly_cumulative_helpers_ignore_later_zero_distance_placeholder(user):
    create_or_update(
        user.id,
        date(2099, 5, 27),
        DiaInput(
            total_pedidos=20,
            agrupados=Decimal("4"),
            dist_t1=15,
            dist_t2=16,
            dist_t3=2,
        ),
    )
    create_or_update(
        user.id,
        date(2099, 5, 28),
        DiaInput(
            total_pedidos=18,
            agrupados=Decimal("3"),
            dist_t1=0,
            dist_t2=0,
            dist_t3=0,
        ),
    )

    records = get_semana(user.id, date(2099, 5, 27))

    assert get_weekly_cumulative_distance_totals(records) == (15, 16, 2)
    assert get_period_dist_bonus(records) == Decimal("53.00")
