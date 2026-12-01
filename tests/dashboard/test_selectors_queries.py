from datetime import date, timedelta
from decimal import Decimal

import pytest

from nomina.core.models import NominaRecord, WeeklyBonus, WeeklyTarget
from nomina.core.services import (
    DiaInput,
    create_or_update,
    save_anticipo,
    save_monthly_ranking,
)
from nomina.dashboard import selectors
from tests.dashboard.selector_golden_helpers import serialize_selector_output


@pytest.fixture
def query_selector_user(user_factory):
    user = user_factory("selector_queries", telegram_id=991_001)
    month_start = date(2026, 5, 1)
    week_starts = [
        date(2026, 4, 27),
        date(2026, 5, 4),
        date(2026, 5, 11),
        date(2026, 5, 18),
    ]

    for offset in range(24):
        day = month_start + timedelta(days=offset)
        create_or_update(
            user.id,
            day,
            DiaInput(
                total_pedidos=20 + offset,
                agrupados=Decimal("4.0"),
                propinas=Decimal("1.25"),
                dist_t1=1 if day.weekday() == 4 else 0,
                dist_t2=1 if day.weekday() == 5 else 0,
                dist_t3=1 if day.weekday() == 6 else 0,
            ),
        )

    for index, week_start in enumerate(week_starts, start=1):
        WeeklyTarget.objects.create(
            user=user,
            semana_inicio=week_start,
            tier1_pedidos=50,
            tier2_pedidos=100,
            tier3_pedidos=150,
            tier1_premio=Decimal("25.00"),
            tier2_premio=Decimal("50.00"),
            tier3_premio=Decimal("75.00"),
        )
        WeeklyBonus.objects.create(
            user=user,
            semana_inicio=week_start,
            tier=1,
            bonus_importe=Decimal(index * 10),
            logrado=True,
            realizados=80 + index,
        )

    save_monthly_ranking(user.id, date(2026, 5, 1), 1, Decimal("100.00"))
    save_anticipo(
        user.id,
        fecha_cobro=date(2026, 5, 20),
        importe=Decimal("25.00"),
        periodo_inicio=date(2026, 5, 18),
        periodo_fin=date(2026, 5, 31),
    )
    NominaRecord.objects.create(
        user=user,
        periodo_inicio=date(2026, 5, 1),
        periodo_fin=date(2026, 5, 31),
        tipo="nomina",
        estado="paid",
        source="receipt",
        bruto=Decimal("1400.00"),
        retenciones=Decimal("150.00"),
        anticipos_pagados=Decimal("25.00"),
        neto=Decimal("1225.00"),
    )
    NominaRecord.objects.create(
        user=user,
        periodo_inicio=date(2026, 5, 18),
        periodo_fin=date(2026, 5, 31),
        tipo="verificacion",
        estado="ok",
        source="telegram",
        bruto=Decimal("500.00"),
        retenciones=Decimal("55.00"),
        neto=Decimal("445.00"),
    )
    return user


def test_list_users_uses_one_prefetched_profile_query_for_staff_view(
    query_selector_user, user_factory, django_assert_num_queries
):
    staff = user_factory("selector_queries_staff", telegram_id=991_002)
    staff.is_staff = True
    staff.save(update_fields=["is_staff"])

    with django_assert_num_queries(1):
        users = selectors.list_users(viewer=staff)
        serialized = serialize_selector_output(users)

    assert serialized[-2:] == [
        {
            "id": query_selector_user.id,
            "username": "selector_queries",
            "telegram_id": 991001,
        },
        {"id": staff.id, "username": "selector_queries_staff", "telegram_id": 991002},
    ]


def test_weekly_summary_query_count_is_constant_for_loaded_week(
    query_selector_user, django_assert_num_queries
):
    with django_assert_num_queries(3):
        weekly = selectors.get_user_weekly_summary(
            user_id=query_selector_user.id, week_start=date(2026, 5, 18)
        )
        serialized = serialize_selector_output(weekly)

    assert serialized["dias_cargados"] == 7
    assert serialized["records"][-1]["fecha"] == "2026-05-24"


def test_period_summary_batches_weekly_bonus_and_target_queries(
    query_selector_user, django_assert_num_queries
):
    # +1 fixed query: the first reto week started before the period and is
    # loaded whole (a week's challenge is paid where the week ends).
    with django_assert_num_queries(5):
        period = selectors.get_user_period_summary(
            user_id=query_selector_user.id,
            anticipo_start=date(2026, 5, 1),
            anticipo_end=date(2026, 5, 31),
            prefer_final=True,
        )
        serialized = serialize_selector_output(period)

    assert serialized["dias_cargados"] == 24
    assert serialized["is_final"] is True
    assert serialized["total_pedidos"] == 756


def test_monthly_summary_uses_fixed_query_count_for_large_month(
    query_selector_user, django_assert_num_queries
):
    # +1 fixed query: the first reto week started before the period and is
    # loaded whole (a week's challenge is paid where the week ends).
    with django_assert_num_queries(7):
        monthly = selectors.get_user_monthly_summary(
            user_id=query_selector_user.id, year=2026, month=5, today=date(2026, 5, 31)
        )
        serialized = serialize_selector_output(monthly)

    assert serialized["dias_trabajados"] == 24
    assert serialized["reto_mes"] == "100.00"
    assert serialized["total_pedidos"] == 756


def test_verification_history_materializes_template_fields_in_one_query(
    query_selector_user, django_assert_num_queries
):
    with django_assert_num_queries(1):
        history = selectors.get_user_verification_history(
            user_id=query_selector_user.id,
            month_start=date(2026, 5, 1),
            month_end=date(2026, 5, 31),
        )
        serialized = serialize_selector_output(history)

    assert serialized[0]["tipo"] == "verificacion"
    assert serialized[0]["user_id"] == query_selector_user.id


def test_executive_overview_composes_optimized_selectors_without_n_plus_one(
    query_selector_user, django_assert_num_queries
):
    # +1 fixed query: the first reto week started before the period and is
    # loaded whole (a week's challenge is paid where the week ends).
    with django_assert_num_queries(15):
        overview = selectors.get_user_executive_overview(
            user_id=query_selector_user.id,
            year=2026,
            month=5,
            reference_date=date(2026, 5, 28),
        )
        serialized = serialize_selector_output(overview)

    assert serialized["metrics"][0]["label"] == "Generado este mes"
    assert serialized["metrics"][2]["value"] == "445.00"


def test_cargar_datos_weekly_context_keeps_weekly_selector_query_budget(
    query_selector_user, django_assert_num_queries
):
    request = type(
        "Request",
        (),
        {
            "method": "GET",
            "GET": {
                "user_id": str(query_selector_user.id),
                "selected_date": "2026-05-22",
            },
        },
    )()

    with django_assert_num_queries(3):
        context = selectors.build_cargar_datos_weekly_context(
            request,
            selected_user_id_func=lambda request, name: int(request.GET[name]),
            selected_date_func=lambda request: date.fromisoformat(
                request.GET["selected_date"]
            ),
        )
        serialized = serialize_selector_output(context["weekly_progress"])

    assert serialized["base_orders"] == 280
    assert serialized["target"] == 150
