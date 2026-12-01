import pytest
from datetime import date
from types import SimpleNamespace
from django.http import HttpRequest, QueryDict

from nomina.dashboard.services import (
    build_cargar_datos_context,
    build_dashboard_controls_context,
    build_dashboard_form_from_post,
    build_initial_partial_context,
    build_verification_csv_rows,
    extract_submitted_user_and_date,
    parse_date_param,
    parse_int_param,
    resolve_monday,
    resolve_month_end,
)
from nomina.dashboard.forms import DailyRecordForm, MonthlyRankingForm

pytestmark = pytest.mark.django_db


def test_services_module_exists():
    import nomina.dashboard.services

    assert nomina.dashboard.services is not None


def test_services_module_declares_phase_one_public_imports():
    import nomina.dashboard.services as services

    assert set(services.__all__) == {
        "build_cargar_datos_context",
        "build_dashboard_controls_context",
        "build_dashboard_form_from_post",
        "build_initial_partial_context",
        "build_monthly_csv_rows",
        "build_verification_csv_rows",
        "extract_submitted_user_and_date",
        "parse_date_param",
        "parse_int_param",
        "resolve_monday",
        "resolve_month_end",
    }


def test_resolve_monday_returns_week_start_for_any_weekday():
    assert resolve_monday(date(2026, 5, 20)) == date(2026, 5, 18)
    assert resolve_monday(date(2026, 5, 24)) == date(2026, 5, 18)


def test_resolve_month_end_handles_regular_and_december_months():
    assert resolve_month_end(2026, 2) == date(2026, 2, 28)
    assert resolve_month_end(2026, 12) == date(2026, 12, 31)


def test_parse_int_param_reads_query_value_and_default():
    request = HttpRequest()
    request.method = "GET"
    request.GET = QueryDict("user_id=42&empty=", mutable=True)

    assert parse_int_param(request, "user_id") == 42
    assert parse_int_param(request, "empty", 7) == 7


def test_parse_int_param_requires_missing_value_without_default():
    request = HttpRequest()
    request.method = "GET"
    request.GET = QueryDict("", mutable=True)

    with pytest.raises(ValueError, match="Missing required query parameter: user_id"):
        parse_int_param(request, "user_id")


def test_parse_date_param_reads_iso_query_value_and_default():
    request = HttpRequest()
    request.method = "GET"
    request.GET = QueryDict("selected_date=2026-05-22&empty=", mutable=True)

    assert parse_date_param(request, "selected_date") == date(2026, 5, 22)
    assert parse_date_param(request, "empty", date(2026, 5, 1)) == date(2026, 5, 1)


def test_parse_date_param_requires_missing_value_without_default():
    request = HttpRequest()
    request.method = "GET"
    request.GET = QueryDict("", mutable=True)

    with pytest.raises(
        ValueError, match="Missing required query parameter: selected_date"
    ):
        parse_date_param(request, "selected_date")


def test_build_verification_csv_rows_formats_header_payloads_and_fallback_values():
    records = (
        SimpleNamespace(
            created_at=date(2026, 5, 16),
            tipo="verificacion",
            estado="diferencias",
            source="dashboard",
            periodo_inicio=date(2026, 5, 1),
            periodo_fin=date(2026, 5, 15),
            receipt_payload={"simples": "120", "agrupados": "30", "bruto": "958.94"},
            expected_payload={"simples": "119", "agrupados": "31", "bruto": "960.00"},
            diff_payload={"simples": "-1", "agrupados": "1", "bruto": "1.06"},
            simples=None,
            agrupados=None,
            bruto=None,
            dist_bonus="12.34",
            propinas="5.00",
            notes="audited",
        ),
        SimpleNamespace(
            created_at=None,
            tipo=None,
            estado=None,
            source=None,
            periodo_inicio=None,
            periodo_fin=None,
            receipt_payload={},
            expected_payload={},
            diff_payload={},
            simples="11",
            agrupados="2",
            bruto="90.00",
            dist_bonus=None,
            propinas=None,
            notes=None,
        ),
    )

    rows = list(build_verification_csv_rows(records))

    assert rows[0][:6] == [
        "created_at",
        "tipo",
        "estado",
        "source",
        "periodo_inicio",
        "periodo_fin",
    ]
    assert rows[1] == [
        "2026-05-16",
        "verificacion",
        "diferencias",
        "dashboard",
        "2026-05-01",
        "2026-05-15",
        "120",
        "30",
        "958.94",
        "119",
        "31",
        "960.00",
        "-1",
        "1",
        "1.06",
        "12.34",
        "5.00",
        "audited",
    ]
    assert rows[2][6:9] == ["11", "2", "90.00"]


def test_build_dashboard_form_from_post_daily_record():
    request = HttpRequest()
    request.method = "POST"
    request.POST = QueryDict(
        "form_type=daily_record&user=1&fecha=2024-01-01&monto=100", mutable=True
    )

    form = build_dashboard_form_from_post(request, "daily_record")
    assert isinstance(form, DailyRecordForm)
    assert form.data["monto"] == "100"


def test_build_dashboard_form_from_post_monthly_ranking():
    request = HttpRequest()
    request.method = "POST"
    request.POST = QueryDict(
        "form_type=monthly_ranking&user=1&anio_mes=2024-01-01", mutable=True
    )

    form = build_dashboard_form_from_post(request, "monthly_ranking")
    assert isinstance(form, MonthlyRankingForm)


def test_extract_submitted_user_and_date_with_fecha():
    request = HttpRequest()
    request.method = "POST"
    request.POST = QueryDict("user=42&fecha=2024-02-15", mutable=True)

    user_id, parsed_date = extract_submitted_user_and_date(
        request, selected_date_func=lambda req: date(2024, 1, 1)
    )
    assert user_id == 42
    assert parsed_date == date(2024, 2, 15)


def test_extract_submitted_user_and_date_with_semana_inicio():
    request = HttpRequest()
    request.method = "POST"
    request.POST = QueryDict("user=99&semana_inicio=2024-03-10", mutable=True)

    user_id, parsed_date = extract_submitted_user_and_date(
        request, selected_date_func=lambda req: date(2024, 1, 1)
    )
    assert user_id == 99
    assert parsed_date == date(2024, 3, 10)


def test_extract_submitted_user_and_date_invalid_data():
    request = HttpRequest()
    request.method = "POST"
    request.POST = QueryDict("user=abc&fecha=invalid-date", mutable=True)

    user_id, parsed_date = extract_submitted_user_and_date(
        request, selected_date_func=lambda req: date(2024, 1, 1)
    )
    assert user_id is None
    assert parsed_date is None


def test_build_cargar_datos_context_initializes_forms_from_selected_user_and_date():
    context = build_cargar_datos_context(
        selected_user_id=7,
        selected_date=date(2026, 5, 22),
        current_payment_range_func=lambda selected_date: (
            date(2026, 5, 18),
            date(2026, 5, 31),
        ),
    )

    assert context["daily_form"].initial == {"user": 7, "fecha": date(2026, 5, 22)}
    assert context["weekly_bonus_form"].initial == {
        "user": 7,
        "semana_inicio": date(2026, 5, 18),
    }
    assert context["weekly_target_form"].initial == {
        "user": 7,
        "semana_inicio": date(2026, 5, 18),
    }
    assert context["monthly_ranking_form"].initial == {
        "user": 7,
        "anio_mes": date(2026, 5, 1),
    }


def test_build_cargar_datos_context_preserves_submitted_form_and_weekly_summary():
    invalid_form = SimpleNamespace()
    weekly = SimpleNamespace(total_pedidos=42)
    progress = {"current": 42, "target": 60}

    context = build_cargar_datos_context(
        daily_form=invalid_form,
        success=True,
        submitted_form_type="daily_record",
        weekly=weekly,
        weekly_progress=progress,
    )

    assert context["daily_form"] is invalid_form
    assert context["success"] is True
    assert context["submitted_form_type"] == "daily_record"
    assert context["weekly"] is weekly
    assert context["weekly_progress"] == progress


def test_build_dashboard_controls_context_preserves_navigation_context():
    request = HttpRequest()
    request.method = "GET"
    request.GET = QueryDict("user_id=9", mutable=True)
    users = (SimpleNamespace(id=7), SimpleNamespace(id=9))

    context = build_dashboard_controls_context(
        request,
        section="weekly",
        selected_date=date(2026, 6, 1),
        selected_user_id_func=lambda request, name, default=None: int(
            request.GET.get(name, default)
        ),
        active_partial_url_name_func=lambda section: f"dashboard-{section}-partial",
        list_users_func=lambda: users,
    )

    assert context == {
        "users": users,
        "selected_user_id": 9,
        "active_partial_url_name": "dashboard-weekly-partial",
        "selected_date": date(2026, 6, 1),
        "previous_date": date(2026, 5, 25),
        "next_date": date(2026, 6, 8),
    }


def test_build_dashboard_controls_context_handles_unavailable_users():
    request = HttpRequest()
    request.method = "GET"
    request.GET = QueryDict("", mutable=True)

    context = build_dashboard_controls_context(
        request,
        section="overview",
        selected_date=date(2026, 6, 1),
        selected_user_id_func=lambda request, name, default=None: default,
        active_partial_url_name_func=lambda section: f"dashboard-{section}-partial",
        list_users_func=lambda: (_ for _ in ()).throw(RuntimeError("db unavailable")),
    )

    assert context["users"] == ()
    assert context["selected_user_id"] is None
    assert context["active_partial_url_name"] == "dashboard-overview-partial"


def test_build_initial_partial_context_builds_monthly_context_from_request_params():
    request = HttpRequest()
    request.method = "GET"
    request.GET = QueryDict("user_id=7&year=2026&month=5", mutable=True)

    template, context = build_initial_partial_context(
        request,
        section="monthly",
        selected_user_id=7,
        selected_date=date(2026, 5, 22),
        selected_user_id_func=lambda request, name, default=None: int(
            request.GET.get(name, default)
        ),
        selected_date_param_func=lambda request, name, default=None: default,
        monday_func=lambda selected_date: date(2026, 5, 18),
        month_end_func=lambda year, month: date(year, month, 31),
        money_func=lambda value: f"money:{value}",
        cargar_datos_weekly_context_func=lambda request: {},
        user_monthly_summary_func=lambda **kwargs: {"monthly_args": kwargs},
    )

    assert template == "partials/dashboard/monthly.html"
    assert context == {
        "monthly": {"monthly_args": {"user_id": 7, "year": 2026, "month": 5}},
        "money": context["money"],
        "user_id": 7,
        "year": 2026,
        "month": 5,
        "export_query": "user_id=7&year=2026&month=5",
    }
    assert context["money"]("10") == "money:10"


def test_build_initial_partial_context_builds_cargar_datos_context_with_weekly_data():
    request = HttpRequest()
    request.method = "GET"
    request.GET = QueryDict("", mutable=True)
    weekly = SimpleNamespace(total_pedidos=42)
    progress = {"current": 42, "target": 60}

    template, context = build_initial_partial_context(
        request,
        section="cargar-datos",
        selected_user_id=7,
        selected_date=date(2026, 5, 22),
        selected_user_id_func=lambda request, name, default=None: default,
        selected_date_param_func=lambda request, name, default=None: default,
        monday_func=lambda selected_date: date(2026, 5, 18),
        month_end_func=lambda year, month: date(year, month, 31),
        money_func=lambda value: value,
        cargar_datos_weekly_context_func=lambda request: {
            "weekly": weekly,
            "weekly_progress": progress,
        },
        current_payment_range_func=lambda selected_date: (
            date(2026, 5, 18),
            date(2026, 5, 31),
        ),
    )

    assert template == "partials/dashboard/cargar_datos.html"
    assert context["daily_form"].initial == {"user": 7, "fecha": date(2026, 5, 22)}
    assert context["weekly"] is weekly
    assert context["weekly_progress"] == progress
