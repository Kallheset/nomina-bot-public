from datetime import date
from decimal import Decimal
from types import SimpleNamespace


def test_selectors_module_declares_phase_one_public_imports():
    import nomina.dashboard.selectors as selectors

    assert set(selectors.__all__) == {
        "build_cargar_datos_weekly_context",
        "get_user_executive_overview",
        "get_user_monthly_summary",
        "get_user_period_summary",
        "get_user_verification_history",
        "get_user_weekly_summary",
        "list_users",
    }


def test_weekly_progress_context_preserves_dashboard_context_shape():
    from nomina.dashboard.selectors import _weekly_progress_context
    from nomina.dashboard.summaries import WeeklyTargetTier

    tiers = (
        WeeklyTargetTier(objetivo=50, premio=Decimal("25.00")),
        WeeklyTargetTier(objetivo=100, premio=Decimal("75.00")),
    )
    weekly = SimpleNamespace(total_pedidos=80, pedidos_reto=120, target_tiers=tiers)

    progress = _weekly_progress_context(weekly)

    assert progress == {
        "current": 120,
        "base_orders": 80,
        "distance_orders": 40,
        "target": 100,
        "percent": 100,
        "tiers": tiers,
    }


def test_weekly_progress_context_handles_missing_targets_without_division_noise():
    from nomina.dashboard.selectors import _weekly_progress_context

    weekly = SimpleNamespace(total_pedidos=12, pedidos_reto=12, target_tiers=())

    progress = _weekly_progress_context(weekly)

    assert progress == {
        "current": 12,
        "base_orders": 12,
        "distance_orders": 0,
        "target": 0,
        "percent": 0,
        "tiers": (),
    }


def test_latest_weekly_distance_record_marks_last_record_with_distance_values():
    from nomina.dashboard.selectors import _latest_weekly_distance_record

    first_distance = SimpleNamespace(dist_t1=1, dist_t2=0, dist_t3=0)
    no_distance = SimpleNamespace(dist_t1=0, dist_t2=0, dist_t3=0)
    latest_distance = SimpleNamespace(dist_t1=0, dist_t2=2, dist_t3=0)

    selected = _latest_weekly_distance_record(
        (first_distance, no_distance, latest_distance)
    )

    assert selected is latest_distance


def test_build_cargar_datos_weekly_context_returns_empty_context_for_bad_input():
    from django.test import RequestFactory

    from nomina.dashboard.selectors import build_cargar_datos_weekly_context

    request = RequestFactory().get("/dashboard/partials/cargar-datos/")

    context = build_cargar_datos_weekly_context(
        request,
        selected_user_id_func=lambda request, name: int(request.GET[name]),
        selected_date_func=lambda request: date.fromisoformat(
            request.GET["selected_date"]
        ),
    )

    assert context == {"weekly": None, "weekly_progress": None}
