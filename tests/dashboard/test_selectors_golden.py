from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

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


@dataclass(frozen=True)
class _NestedSnapshot:
    created: date
    amount: Decimal


@dataclass(frozen=True)
class _Snapshot:
    nested: _NestedSnapshot
    values: tuple[Decimal, ...]


def test_serialize_selector_output_normalizes_dataclasses_dates_and_decimals():
    value = _Snapshot(
        nested=_NestedSnapshot(date(2099, 5, 3), Decimal("12.30")),
        values=(Decimal("1.50"),),
    )

    assert serialize_selector_output(value) == {
        "nested": {"created": "2099-05-03", "amount": "12.30"},
        "values": ["1.50"],
    }


def test_selector_private_query_compatibility_seams(monkeypatch):
    payment_entry = SimpleNamespace(
        period_start=date(2099, 2, 1),
        period_end=date(2099, 2, 15),
    )
    monkeypatch.setattr(selectors, "get_next_payment", lambda today: payment_entry)

    assert selectors._current_payment_range(date(2099, 1, 1)) == (
        date(2099, 2, 1),
        date(2099, 2, 15),
    )

    class FakeQuerySet:
        only_args = None

        def filter(self, **kwargs):
            return self

        def only(self, *fields):
            self.only_args = fields
            return self

        def order_by(self, *fields):
            return ("sentinel-record",)

    fake_records = FakeQuerySet()
    fake_daily_record = SimpleNamespace(objects=fake_records)
    monkeypatch.setattr(selectors, "DailyRecord", fake_daily_record)
    monkeypatch.setattr(selectors, "DAILY_RECORD_SELECTOR_FIELDS", ("id", "fecha"))

    assert selectors._daily_records_for_period(
        7, date(2099, 1, 1), date(2099, 1, 2)
    ) == ("sentinel-record",)
    assert fake_records.only_args == ("id", "fecha")


def test_selector_private_aggregate_and_final_record_seams(monkeypatch):
    class FakeAnticipoQuerySet:
        aggregate_kwargs = None

        def filter(self, **kwargs):
            return self

        def aggregate(self, **kwargs):
            self.aggregate_kwargs = kwargs
            return {"total": Decimal("12.50")}

    fake_anticipos = FakeAnticipoQuerySet()
    fake_anticipo_model = SimpleNamespace(objects=fake_anticipos)
    monkeypatch.setattr(selectors, "Anticipo", fake_anticipo_model)
    monkeypatch.setattr(selectors, "Sum", lambda field: ("sum", field))

    assert selectors._anticipos_total(
        7, date(2099, 1, 1), date(2099, 1, 31)
    ) == Decimal("12.50")
    assert fake_anticipos.aggregate_kwargs == {"total": ("sum", "importe")}

    class FakeRankingQuerySet:
        def filter(self, **kwargs):
            return self

        def values_list(self, *args, **kwargs):
            return [Decimal("30.00")]

    fake_ranking_model = SimpleNamespace(objects=FakeRankingQuerySet())
    monkeypatch.setattr(selectors, "MonthlyRanking", fake_ranking_model)

    assert selectors._monthly_ranking_prize(7, 2099, 1) == Decimal("30.00")

    q_calls = []

    class FakeCondition:
        def __init__(self, value):
            self.value = value

        def __and__(self, other):
            return FakeCondition(("and", self.value, other.value))

        def __or__(self, other):
            return FakeCondition(("or", self.value, other.value))

    def fake_q(**kwargs):
        q_calls.append(kwargs)
        return FakeCondition(kwargs)

    class FakeNominaQuerySet:
        positional_filters = []

        def filter(self, *args, **kwargs):
            if args:
                self.positional_filters.extend(args)
            return self

        def only(self, *fields):
            return self

        def exclude(self, **kwargs):
            return self

        def order_by(self, *fields):
            return self

        def first(self):
            return "final-record"

    fake_nomina_records = FakeNominaQuerySet()
    fake_nomina_model = SimpleNamespace(objects=fake_nomina_records)
    monkeypatch.setattr(selectors, "NominaRecord", fake_nomina_model)
    monkeypatch.setattr(selectors, "Q", fake_q)

    assert (
        selectors._get_final_period_record(7, date(2099, 1, 1), date(2099, 1, 31))
        == "final-record"
    )
    assert q_calls == [
        {"neto__isnull": False},
        {"bruto__isnull": False},
        {"retenciones__isnull": False},
    ]
    assert fake_nomina_records.positional_filters


@pytest.fixture
def selector_user(user_factory):
    user = user_factory("selector_golden", telegram_id=990_001)
    week_start = date(2026, 5, 18)
    entries = (
        (week_start, 40, Decimal("10.0"), Decimal("5.25"), 2, 1, 0),
        (week_start + timedelta(days=1), 35, Decimal("8.0"), Decimal("3.75"), 0, 0, 0),
        (week_start + timedelta(days=4), 50, Decimal("12.5"), Decimal("7.00"), 4, 2, 1),
        (date(2026, 5, 25), 30, Decimal("5.0"), Decimal("4.00"), 1, 0, 0),
    )
    for day, total, grouped, tips, dist_t1, dist_t2, dist_t3 in entries:
        create_or_update(
            user.id,
            day,
            DiaInput(
                total_pedidos=total,
                agrupados=grouped,
                propinas=tips,
                dist_t1=dist_t1,
                dist_t2=dist_t2,
                dist_t3=dist_t3,
            ),
        )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=week_start,
        tier1_pedidos=80,
        tier2_pedidos=120,
        tier3_pedidos=160,
        tier1_premio=Decimal("50.00"),
        tier2_premio=Decimal("100.00"),
        tier3_premio=Decimal("150.00"),
    )
    WeeklyBonus.objects.create(
        user=user,
        semana_inicio=week_start,
        tier=2,
        bonus_importe=Decimal("100.00"),
        logrado=True,
        realizados=132,
    )
    save_monthly_ranking(user.id, date(2026, 5, 1), 2, Decimal("50.00"))
    save_anticipo(
        user.id,
        fecha_cobro=date(2026, 5, 21),
        importe=Decimal("75.50"),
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
        ajuste_minimo=Decimal("2.50"),
        bruto=Decimal("1234.56"),
        retenciones=Decimal("120.00"),
        anticipos_pagados=Decimal("75.50"),
        neto=Decimal("1039.06"),
    )
    NominaRecord.objects.create(
        user=user,
        periodo_inicio=date(2026, 5, 18),
        periodo_fin=date(2026, 5, 31),
        tipo="verificacion",
        estado="ok",
        source="telegram",
        simples=Decimal("70.0"),
        agrupados=Decimal("35.5"),
        bruto=Decimal("400.00"),
        retenciones=Decimal("40.00"),
        neto=Decimal("360.00"),
    )
    return user


def test_list_users_golden_for_staff_and_non_staff(selector_user, user_factory):
    staff = user_factory("selector_staff", telegram_id=990_002)
    staff.is_staff = True
    staff.save(update_fields=["is_staff"])

    assert serialize_selector_output(selectors.list_users(viewer=selector_user)) == [
        {"id": selector_user.id, "username": "selector_golden", "telegram_id": 990001}
    ]
    staff_view = serialize_selector_output(selectors.list_users(viewer=staff))
    assert staff_view[-2:] == [
        {"id": selector_user.id, "username": "selector_golden", "telegram_id": 990001},
        {"id": staff.id, "username": "selector_staff", "telegram_id": 990002},
    ]


def test_weekly_summary_golden(selector_user):
    weekly = selectors.get_user_weekly_summary(
        user_id=selector_user.id, week_start=date(2026, 5, 18)
    )

    assert serialize_selector_output(weekly) == {
        "semana_inicio": "2026-05-18",
        "domingo": "2026-05-24",
        "dias_cargados": 3,
        "dias_transcurridos": 7,
        "total_pedidos": 125,
        "pedidos_reto": 133,
        "bruto_pedidos": "268.76",
        "bruto_total": "384.76",
        "total_earnings": "384.76",
        "retenciones": "42.41",
        "neto": "342.35",
        "dist_bonus": "11.00",
        "propinas": "16.00",
        "reto_semanal": "100.00",
        "target_tiers": [
            {"objetivo": 80, "premio": "50.00"},
            {"objetivo": 120, "premio": "100.00"},
            {"objetivo": 160, "premio": "150.00"},
        ],
        "bonus": {
            "tier": 2,
            "importe": "100.00",
            "logrado": True,
            "realizados": 132,
        },
        "records": [
            {
                "fecha": "2026-05-18",
                "total_pedidos": 40,
                "simples": "20.0",
                "agrupados": "10.0",
                "dist_t1": 2,
                "dist_t2": 1,
                "dist_t3": 0,
                "dist_bonus": "4.00",
                "propinas": "5.25",
                "captured_at": weekly.records[0].captured_at.isoformat(),
                "is_distance_used": False,
            },
            {
                "fecha": "2026-05-19",
                "total_pedidos": 35,
                "simples": "19.0",
                "agrupados": "8.0",
                "dist_t1": 0,
                "dist_t2": 0,
                "dist_t3": 0,
                "dist_bonus": "0.00",
                "propinas": "3.75",
                "captured_at": weekly.records[1].captured_at.isoformat(),
                "is_distance_used": False,
            },
            {
                "fecha": "2026-05-22",
                "total_pedidos": 50,
                "simples": "25.0",
                "agrupados": "12.5",
                "dist_t1": 4,
                "dist_t2": 2,
                "dist_t3": 1,
                "dist_bonus": "11.00",
                "propinas": "7.00",
                "captured_at": weekly.records[2].captured_at.isoformat(),
                "is_distance_used": True,
            },
        ],
    }


def test_weekly_summary_uses_selector_scoped_daily_record_query(
    selector_user, monkeypatch
):
    def fail_service_lookup(*args, **kwargs):
        raise AssertionError("weekly selector must query its own scoped records")

    monkeypatch.setattr(selectors.services, "get_semana", fail_service_lookup)

    weekly = selectors.get_user_weekly_summary(
        user_id=selector_user.id, week_start=date(2026, 5, 18)
    )

    assert serialize_selector_output(
        {
            "dias_cargados": weekly.dias_cargados,
            "total_pedidos": weekly.total_pedidos,
            "reto_semanal": weekly.reto_semanal,
            "record_dates": [record.fecha for record in weekly.records],
        }
    ) == {
        "dias_cargados": 3,
        "total_pedidos": 125,
        "reto_semanal": "100.00",
        "record_dates": ["2026-05-18", "2026-05-19", "2026-05-22"],
    }


def test_period_summary_golden_prefers_final_record(selector_user):
    period = selectors.get_user_period_summary(
        user_id=selector_user.id,
        anticipo_start=date(2026, 5, 1),
        anticipo_end=date(2026, 5, 31),
        prefer_final=True,
    )

    assert serialize_selector_output(period) == {
        "dias_cargados": 4,
        "bruto_pedidos": "334.36",
        "dist_bonus": "12.00",
        "propinas": "20.00",
        "reto": "100.00",
        "reto_estimado": False,
        "bruto_total": "1234.56",
        "retenciones": "120.00",
        "neto": "1039.06",
        "weeks": [],
        "historial": [],
        "is_final": True,
        "total_pedidos": 155,
    }


def test_period_summary_uses_selector_scoped_daily_record_query(
    selector_user, monkeypatch
):
    def fail_service_lookup(*args, **kwargs):
        raise AssertionError("period selector must query its own scoped records")

    monkeypatch.setattr(selectors.services, "get_periodo", fail_service_lookup)

    period = selectors.get_user_period_summary(
        user_id=selector_user.id,
        anticipo_start=date(2026, 5, 1),
        anticipo_end=date(2026, 5, 31),
        prefer_final=True,
    )

    assert serialize_selector_output(
        {
            "dias_cargados": period.dias_cargados,
            "bruto_pedidos": period.bruto_pedidos,
            "reto": period.reto,
            "is_final": period.is_final,
            "total_pedidos": period.total_pedidos,
        }
    ) == {
        "dias_cargados": 4,
        "bruto_pedidos": "334.36",
        "reto": "100.00",
        "is_final": True,
        "total_pedidos": 155,
    }


def test_period_summary_rejects_invalid_ranges(selector_user):
    with pytest.raises(ValueError, match="Invalid date range"):
        selectors.get_user_period_summary(
            user_id=selector_user.id,
            anticipo_start=date(2026, 6, 1),
            anticipo_end=date(2026, 5, 1),
        )


def test_monthly_summary_golden(selector_user):
    monthly = selectors.get_user_monthly_summary(
        user_id=selector_user.id, year=2026, month=5, today=date(2026, 5, 31)
    )

    assert serialize_selector_output(monthly) == {
        "empty": False,
        "mes_inicio": "2026-05-01",
        "mes_fin": "2026-05-31",
        "dias_trabajados": 4,
        "dist": "12.00",
        "propinas": "20.00",
        "reto_semanal": "100.00",
        "reto_mes": "50.00",
        "ajuste": "2.50",
        "bruto_total": "1234.56",
        "retenciones": "120.00",
        "anticipos": "75.50",
        "neto": "1039.06",
        "weeks": [],
        "simples": "84.0",
        "agrupados": "35.5",
        "bruto_pedidos": "334.36",
        "vehiculo": "175.00",
        "total_pedidos": 155,
    }


def test_monthly_summary_uses_selector_scoped_queries_and_aggregate(
    selector_user, monkeypatch
):
    def fail_service_lookup(*args, **kwargs):
        raise AssertionError("monthly selector must query optimized data directly")

    monkeypatch.setattr(selectors.services, "get_mes", fail_service_lookup)
    monkeypatch.setattr(
        selectors.services, "get_premio_ranking_mes", fail_service_lookup
    )

    monthly = selectors.get_user_monthly_summary(
        user_id=selector_user.id, year=2026, month=5, today=date(2026, 5, 31)
    )

    assert serialize_selector_output(
        {
            "dias_trabajados": monthly.dias_trabajados,
            "reto_mes": monthly.reto_mes,
            "anticipos": monthly.anticipos,
            "neto": monthly.neto,
            "total_pedidos": monthly.total_pedidos,
        }
    ) == {
        "dias_trabajados": 4,
        "reto_mes": "50.00",
        "anticipos": "75.50",
        "neto": "1039.06",
        "total_pedidos": 155,
    }


def test_verification_history_golden_and_invalid_range(selector_user):
    history = selectors.get_user_verification_history(
        user_id=selector_user.id,
        month_start=date(2026, 5, 1),
        month_end=date(2026, 5, 31),
    )

    assert serialize_selector_output(history)[0] | {"created_at": "<stable>"} == {
        "user_id": selector_user.id,
        "periodo_inicio": "2026-05-18",
        "periodo_fin": "2026-05-31",
        "tipo": "verificacion",
        "estado": "ok",
        "source": "telegram",
        "simples": "70.0",
        "agrupados": "35.5",
        "dist_t1": 0,
        "dist_t2": 0,
        "dist_t3": 0,
        "dist_bonus": None,
        "reto_semanal": None,
        "reto_mes": None,
        "vehiculo": None,
        "propinas": None,
        "ajuste_minimo": None,
        "bruto": "400.00",
        "retenciones": "40.00",
        "anticipos_pagados": None,
        "neto": "360.00",
        "receipt_payload": None,
        "expected_payload": None,
        "diff_payload": None,
        "notes": None,
        "created_at": "<stable>",
    }
    with pytest.raises(ValueError, match="Invalid date range"):
        selectors.get_user_verification_history(
            user_id=selector_user.id,
            month_start=date(2026, 6, 1),
            month_end=date(2026, 5, 1),
        )


def test_verification_history_loads_template_fields_without_extra_queries(
    selector_user, django_assert_num_queries
):
    with django_assert_num_queries(1):
        history = selectors.get_user_verification_history(
            user_id=selector_user.id,
            month_start=date(2026, 5, 1),
            month_end=date(2026, 5, 31),
        )
        assert serialize_selector_output(history)[0] | {"created_at": "<stable>"} == {
            "user_id": selector_user.id,
            "periodo_inicio": "2026-05-18",
            "periodo_fin": "2026-05-31",
            "tipo": "verificacion",
            "estado": "ok",
            "source": "telegram",
            "simples": "70.0",
            "agrupados": "35.5",
            "dist_t1": 0,
            "dist_t2": 0,
            "dist_t3": 0,
            "dist_bonus": None,
            "reto_semanal": None,
            "reto_mes": None,
            "vehiculo": None,
            "propinas": None,
            "ajuste_minimo": None,
            "bruto": "400.00",
            "retenciones": "40.00",
            "anticipos_pagados": None,
            "neto": "360.00",
            "receipt_payload": None,
            "expected_payload": None,
            "diff_payload": None,
            "notes": None,
            "created_at": "<stable>",
        }


def test_executive_overview_golden(selector_user):
    overview = selectors.get_user_executive_overview(
        user_id=selector_user.id,
        year=2026,
        month=5,
        reference_date=date(2026, 5, 28),
    )

    assert serialize_selector_output(overview) == {
        "metrics": [
            {
                "label": "Generado este mes",
                "value": "1234.56",
                "detail": "155 pedidos – Bruto generado antes de retenciones y anticipos",
            },
            {
                "label": "Neto mensual estimado",
                "value": "1039.06",
                "detail": "Estimación mensual; no es el próximo pago",
            },
            {
                "label": "Cobro final calendario",
                "value": "360.00",
                "detail": "155 pedidos – Periodo anterior: 18/05/2026 al 31/05/2026 · Nómina final registrada · Cobro 04/06/2026",
            },
            {
                "label": "Semana actual",
                "value": 30,
                "detail": "1/7 días cargados · generación, no cobro",
            },
        ],
        "alerts": [
            {
                "level": "warning",
                "title": "Faltan días por cargar",
                "detail": "Revisá si hay jornadas pendientes en la semana actual.",
            }
        ],
    }


def test_build_cargar_datos_weekly_context_golden(selector_user):
    request = type(
        "Request",
        (),
        {
            "method": "GET",
            "GET": {"user_id": str(selector_user.id), "selected_date": "2026-05-22"},
        },
    )()

    context = selectors.build_cargar_datos_weekly_context(
        request,
        selected_user_id_func=lambda request, name: int(request.GET[name]),
        selected_date_func=lambda request: date.fromisoformat(
            request.GET["selected_date"]
        ),
    )

    assert serialize_selector_output(context["weekly_progress"]) == {
        "current": 133,
        "base_orders": 125,
        "distance_orders": 8,
        "target": 160,
        "percent": 83,
        "tiers": [
            {"objetivo": 80, "premio": "50.00"},
            {"objetivo": 120, "premio": "100.00"},
            {"objetivo": 160, "premio": "150.00"},
        ],
    }


def test_edge_selector_paths_golden(user_factory, monkeypatch):
    user = user_factory("selector_edges", telegram_id=990_003)
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2026, 6, 1),
        tier1_pedidos=1,
        tier2_pedidos=2,
        tier3_pedidos=3,
        tier1_premio=Decimal("10.00"),
        tier2_premio=Decimal("20.00"),
        tier3_premio=Decimal("30.00"),
    )
    create_or_update(
        user.id,
        date(2026, 6, 1),
        DiaInput(total_pedidos=5, agrupados=Decimal("1.0"), propinas=Decimal("0")),
    )

    weekly_without_bonus = selectors.get_user_weekly_summary(
        user_id=user.id, week_start=date(2026, 6, 1)
    )
    empty_period = selectors.get_user_period_summary(
        user_id=user.id,
        anticipo_start=date(2026, 7, 1),
        anticipo_end=date(2026, 7, 31),
    )
    empty_month = selectors.get_user_monthly_summary(
        user_id=user.id, year=2026, month=7, today=date(2026, 7, 31)
    )

    assert serialize_selector_output(
        {
            "december_end": selectors._month_end(2026, 12),
            "unreached_reto": selectors._derive_reto_from_target(
                WeeklyTarget(
                    tier1_pedidos=10,
                    tier2_pedidos=20,
                    tier3_pedidos=30,
                    tier1_premio=Decimal("10.00"),
                    tier2_premio=Decimal("20.00"),
                    tier3_premio=Decimal("30.00"),
                ),
                5,
            ),
            "weekly_reto": weekly_without_bonus.reto_semanal,
            "weekly_bonus": weekly_without_bonus.bonus,
            "empty_period": empty_period,
            "empty_month": empty_month,
            "current_payment_range": selectors._current_payment_range(
                date(2026, 5, 20)
            ),
            "fallback_payment_range": selectors._current_payment_range(
                date(2099, 1, 1)
            ),
        }
    ) == {
        "december_end": "2026-12-31",
        "unreached_reto": "0",
        "weekly_reto": "30.00",
        "weekly_bonus": None,
        "empty_period": {
            "dias_cargados": 0,
            "bruto_pedidos": "0.00",
            "dist_bonus": "0.00",
            "propinas": "0",
            "reto": "0",
            "reto_estimado": False,
            "bruto_total": "0.00",
            "retenciones": "0.00",
            "neto": "0.00",
            "weeks": [],
            "historial": [],
            "is_final": False,
            "total_pedidos": 0,
        },
        "empty_month": {
            "empty": True,
            "mes_inicio": "2026-07-01",
            "mes_fin": "2026-07-31",
            "dias_trabajados": 0,
            "dist": "0.00",
            "propinas": "0",
            "reto_semanal": "0",
            "reto_mes": "0",
            "ajuste": "0",
            "bruto_total": "0.00",
            "retenciones": "0.00",
            "anticipos": "0",
            "neto": "0.00",
            "weeks": [],
            "simples": "0",
            "agrupados": "0",
            "bruto_pedidos": "0.00",
            "vehiculo": "0",
            "total_pedidos": 0,
        },
        "current_payment_range": ["2026-05-18", "2026-05-31"],
        "fallback_payment_range": ["2027-12-27", "2027-12-31"],
    }

    post_request = type(
        "Request",
        (),
        {
            "method": "POST",
            "POST": {"user": str(user.id), "semana_inicio": "2026-06-03"},
        },
    )()
    post_context = selectors.build_cargar_datos_weekly_context(
        post_request,
        selected_user_id_func=lambda request, name: None,
        selected_date_func=lambda request: None,
    )
    assert serialize_selector_output(post_context["weekly_progress"]) == {
        "current": 5,
        "base_orders": 5,
        "distance_orders": 0,
        "target": 3,
        "percent": 100,
        "tiers": [
            {"objetivo": 1, "premio": "10.00"},
            {"objetivo": 2, "premio": "20.00"},
            {"objetivo": 3, "premio": "30.00"},
        ],
    }

    monkeypatch.setattr(
        selectors,
        "get_user_weekly_summary",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    failed_context = selectors.build_cargar_datos_weekly_context(
        post_request,
        selected_user_id_func=lambda request, name: None,
        selected_date_func=lambda request: None,
    )
    assert failed_context == {"weekly": None, "weekly_progress": None}

    from nomina.core import payment_calendar

    monkeypatch.setattr(payment_calendar, "PAYMENT_CALENDAR", [])
    assert selectors._current_payment_range(date(2099, 1, 1)) == (None, None)


def test_executive_overview_prefers_month_final_when_payment_period_is_not_final(
    user_factory,
):
    user = user_factory("selector_month_final", telegram_id=990_004)
    NominaRecord.objects.create(
        user=user,
        periodo_inicio=date(2026, 5, 1),
        periodo_fin=date(2026, 5, 31),
        tipo="nomina",
        estado="paid",
        source="receipt",
        bruto=Decimal("700.00"),
        retenciones=Decimal("70.00"),
        anticipos_pagados=Decimal("10.00"),
        neto=Decimal("620.00"),
    )

    overview = selectors.get_user_executive_overview(
        user_id=user.id,
        year=2026,
        month=5,
        reference_date=date(2026, 5, 28),
    )

    assert serialize_selector_output(overview.metrics[2]) == {
        "label": "Cobro final calendario",
        "value": "620.00",
        "detail": "0 pedidos – Periodo anterior: 01/05/2026 al 31/05/2026 · Nómina final registrada · Cobro 04/06/2026",
    }
