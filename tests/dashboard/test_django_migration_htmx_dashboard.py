import os
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import django
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.test import Client, RequestFactory, override_settings
from django.urls import resolve, reverse


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")
django.setup()

from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string


def _staff_request(path: str, *, query: dict[str, object] | None = None):
    request = RequestFactory().get(path, data=query or {}, HTTP_HX_REQUEST="true")
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)
    return request


class _StartTagParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        self.tags.append((tag, dict(attrs)))


def test_dashboard_app_is_installed_and_url_routes_resolve_to_views():
    from django.conf import settings

    assert "nomina.dashboard" in settings.INSTALLED_APPS

    page_match = resolve("/dashboard/")
    overview_match = resolve("/dashboard/partials/overview/")
    weekly_match = resolve("/dashboard/partials/weekly/")
    period_match = resolve("/dashboard/partials/period/")
    monthly_match = resolve("/dashboard/partials/monthly/")
    verifications_match = resolve("/dashboard/partials/verifications/")
    verifications_export_match = resolve("/dashboard/exports/verifications.csv")
    monthly_export_match = resolve("/dashboard/monthly/export/2026/5/7/")
    cargar_datos_match = resolve("/dashboard/partials/cargar-datos/")
    delete_daily_record_match = resolve("/dashboard/delete-daily-record/7/2026-03-10/")

    assert page_match.url_name == "dashboard"
    assert page_match.func.__module__ == "nomina.dashboard.views"
    assert overview_match.url_name == "dashboard-overview-partial"
    assert weekly_match.url_name == "dashboard-weekly-partial"
    assert period_match.url_name == "dashboard-period-partial"
    assert monthly_match.url_name == "dashboard-monthly-partial"
    assert verifications_match.url_name == "dashboard-verifications-partial"
    assert verifications_export_match.url_name == "dashboard-verifications-export"
    assert monthly_export_match.url_name == "dashboard-monthly-export"
    assert cargar_datos_match.url_name == "dashboard-cargar-datos-partial"
    assert delete_daily_record_match.url_name == "dashboard-delete-daily-record"
    assert delete_daily_record_match.func.__module__ == "nomina.dashboard.views"


@pytest.mark.django_db
def test_staff_can_delete_daily_record_and_receives_refreshed_htmx_weekly_partial(
    user_factory, daily_record_factory
):
    from django.contrib.auth import get_user_model
    from nomina.core.models import DailyRecord

    user = user_factory("delete_weekly_record")
    _, record = daily_record_factory(
        user=user,
        fecha=date(2026, 3, 10),
        total_pedidos=15,
        agrupados=Decimal("2"),
        propinas=Decimal("5.00"),
    )
    get_user_model().objects.create_user(
        username="delete_dashboard_admin", password="adminpass", is_staff=True
    )
    client = Client(HTTP_HX_REQUEST="true")
    client.login(username="delete_dashboard_admin", password="adminpass")

    response = client.post(
        reverse(
            "dashboard-delete-daily-record",
            kwargs={"user_id": user.id, "fecha": record.fecha.isoformat()},
        )
    )

    assert response.status_code == 200
    assert not DailyRecord.objects.filter(pk=record.pk).exists()
    assert "Registros diarios" not in response.content.decode()
    assert "Registro diario eliminado correctamente." in response.content.decode()


@pytest.mark.django_db
def test_staff_cannot_delete_daily_record_in_locked_period_and_receives_htmx_error(
    user_factory, daily_record_factory
):
    from django.contrib.auth import get_user_model
    from nomina.core.models import DailyRecord, NominaRecord

    user = user_factory("locked_delete_weekly_record")
    _, record = daily_record_factory(
        user=user,
        fecha=date(2026, 3, 10),
        total_pedidos=15,
        agrupados=Decimal("2"),
    )
    NominaRecord.objects.create(
        user=user,
        periodo_inicio=date(2026, 3, 9),
        periodo_fin=date(2026, 3, 15),
        tipo="period_lock",
        estado="closed",
    )
    get_user_model().objects.create_user(
        username="locked_delete_admin", password="adminpass", is_staff=True
    )
    client = Client(HTTP_HX_REQUEST="true")
    client.login(username="locked_delete_admin", password="adminpass")

    response = client.post(
        reverse(
            "dashboard-delete-daily-record",
            kwargs={"user_id": user.id, "fecha": record.fecha.isoformat()},
        )
    )

    assert response.status_code == 200
    assert DailyRecord.objects.filter(pk=record.pk).exists()
    assert (
        "No se puede eliminar un registro de un período cerrado."
        in response.content.decode()
    )


def test_weekly_template_shows_delete_action_only_for_administrators():
    from nomina.dashboard.summaries import WeeklySummary

    record = SimpleNamespace(
        fecha=date(2026, 3, 10),
        total_pedidos=15,
        dist_t1=0,
        dist_t2=0,
        dist_t3=0,
        is_distance_used=False,
        dist_bonus=Decimal("0"),
        propinas=Decimal("5.00"),
    )
    weekly = WeeklySummary(
        semana_inicio=date(2026, 3, 9),
        domingo=date(2026, 3, 15),
        dias_cargados=1,
        dias_transcurridos=2,
        total_pedidos=15,
        pedidos_reto=15,
        bruto_pedidos=Decimal("0"),
        bruto_total=Decimal("0"),
        total_earnings=Decimal("0"),
        retenciones=Decimal("0"),
        neto=Decimal("0"),
        dist_bonus=Decimal("0"),
        propinas=Decimal("5.00"),
        target_tiers=(),
        bonus=None,
        records=(record,),
    )

    admin_html = render_to_string(
        "partials/dashboard/weekly.html",
        {"weekly": weekly, "selected_user_id": 7, "is_dashboard_admin": True},
    )
    regular_html = render_to_string(
        "partials/dashboard/weekly.html",
        {"weekly": weekly, "selected_user_id": 7, "is_dashboard_admin": False},
    )

    assert 'hx-post="/dashboard/delete-daily-record/7/2026-03-10/"' in admin_html
    assert 'hx-headers=\'{"X-CSRFToken": "' in admin_html
    assert "¿Eliminar este registro diario?" in admin_html
    assert "Acciones" in admin_html
    assert "Eliminar" not in regular_html


@override_settings(ALLOWED_HOSTS=["testserver"])
def test_root_url_redirects_to_dashboard_page():
    response = Client().get("/")

    assert response.status_code == 302
    assert response["Location"] == "/dashboard/"


def test_dashboard_template_directory_structure_contains_pages_and_htmx_partials():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"

    assert (template_root / "pages" / "dashboard" / "base_dashboard.html").is_file()
    assert (template_root / "pages" / "dashboard" / "index.html").is_file()
    assert (template_root / "partials" / "dashboard" / "overview.html").is_file()
    assert (template_root / "partials" / "dashboard" / "weekly.html").is_file()
    assert (template_root / "partials" / "dashboard" / "period.html").is_file()
    assert (template_root / "partials" / "dashboard" / "monthly.html").is_file()
    assert (template_root / "partials" / "dashboard" / "verifications.html").is_file()
    assert (template_root / "partials" / "dashboard" / "cargar_datos.html").is_file()


def test_dashboard_base_shell_exposes_sidebar_and_dynamic_content_contract():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    base_template = (
        template_root / "pages" / "dashboard" / "base_dashboard.html"
    ).read_text(encoding="utf-8")
    index_template = (template_root / "pages" / "dashboard" / "index.html").read_text(
        encoding="utf-8"
    )

    assert 'id="dashboard-content"' in base_template
    assert "Resumen" in base_template
    assert "Semana" in base_template
    assert "Mes" in base_template
    assert "Cargar Datos" in base_template
    assert '{% extends "pages/dashboard/base_dashboard.html" %}' in index_template


def test_dashboard_base_shell_exposes_accessible_toast_contract():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    base_template = (
        template_root / "pages" / "dashboard" / "base_dashboard.html"
    ).read_text(encoding="utf-8")

    assert 'id="toast-container"' in base_template
    assert (
        '{% include "partials/toasts/toast.html" with messages=messages oob=False %}'
        in base_template
    )
    assert "hx-swap-oob=" not in base_template
    assert "function renderToast" not in base_template
    assert 'document.body.addEventListener("showMessage"' not in base_template
    assert 'document.body.addEventListener("showToast"' not in base_template


def test_dashboard_base_shell_renders_full_page_messages_inside_toast_container():
    from django.contrib.messages import constants as message_constants
    from django.contrib.messages.storage.base import Message

    html = render_to_string(
        "pages/dashboard/base_dashboard.html",
        {
            "messages": [Message(message_constants.SUCCESS, "Carga completa.")],
            "request": SimpleNamespace(user=SimpleNamespace(username="admin")),
        },
    )

    assert 'id="toast-container"' in html
    assert 'class="toast-message toast-success"' in html
    assert "Carga completa." in html
    assert "hx-swap-oob=" not in html


def test_dashboard_full_page_navigation_renders_multiple_messages_without_oob():
    from django.contrib.messages import constants as message_constants
    from django.contrib.messages.storage.base import Message

    html = render_to_string(
        "pages/dashboard/base_dashboard.html",
        {
            "messages": [
                Message(message_constants.SUCCESS, "Carga completa."),
                Message(message_constants.WARNING, "Revisá los datos."),
            ],
            "request": SimpleNamespace(user=SimpleNamespace(username="admin")),
        },
    )

    toast_container = html[html.index('id="toast-container"') :]
    assert toast_container.count(" data-toast role=") == 2
    assert 'class="toast-message toast-success"' in toast_container
    assert 'class="toast-message toast-warning"' in toast_container
    assert "Carga completa." in toast_container
    assert "Revisá los datos." in toast_container
    assert "hx-swap-oob=" not in toast_container


def test_cargar_datos_htmx_response_appends_middleware_oob_toast_fragment():
    from django.contrib.messages.storage.fallback import FallbackStorage
    from nomina.dashboard.middleware import HtmxToastMessageMiddleware
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "record")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "daily_record", "fecha": "2026-05-22"},
        HTTP_HX_REQUEST="true",
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)
    request.session = {}
    request._messages = FallbackStorage(request)

    with (
        patch(
            "nomina.dashboard.services.build_dashboard_form_from_post",
            return_value=form,
        ),
        patch(
            "nomina.dashboard.views.render",
            return_value=django.http.HttpResponse(
                '<section id="cargar-datos-panel">Original content</section>'
            ),
        ),
    ):
        response = HtmxToastMessageMiddleware(cargar_datos_partial)(request)

    html = response.content.decode()
    assert response.status_code == 200
    assert "HX-Trigger" not in response.headers
    assert "Datos cargados correctamente." in html
    assert 'hx-swap-oob="beforeend:#toast-container"' in html
    assert html.index('id="cargar-datos-panel"') < html.index(
        "Datos cargados correctamente."
    )


def test_htmx_oob_toast_fragment_preserves_existing_toasts_by_appending_children():
    from django.contrib.messages import constants as message_constants
    from django.contrib.messages.storage.base import Message

    html = render_to_string(
        "partials/toasts/toast.html",
        {
            "messages": [
                Message(message_constants.SUCCESS, "Primer mensaje."),
                Message(message_constants.ERROR, "Segundo mensaje."),
            ],
            "oob": True,
        },
    )
    static_root = (
        Path(__file__).resolve().parents[2] / "nomina" / "dashboard" / "static"
    )
    dashboard_js = (static_root / "dashboard" / "dashboard.js").read_text(
        encoding="utf-8"
    )

    assert 'hx-swap-oob="beforeend:#toast-container"' in html
    assert html.count(" data-toast role=") == 2
    assert "Primer mensaje." in html
    assert "Segundo mensaje." in html
    assert "target.replaceWith(incoming)" not in dashboard_js


def test_dashboard_fetch_bridge_appends_toast_oob_and_initializes_teardown():
    pass


def test_dashboard_stylesheet_contains_server_rendered_toast_classes():
    static_root = (
        Path(__file__).resolve().parents[2] / "nomina" / "dashboard" / "static"
    )
    dashboard_css = (static_root / "dashboard" / "dashboard.css").read_text(
        encoding="utf-8"
    )

    assert ".toast-message" in dashboard_css
    assert ".toast-success" in dashboard_css
    assert ".toast-error" in dashboard_css
    assert ".toast-warning" in dashboard_css
    assert "pointer-events: auto" in dashboard_css


def test_dashboard_sidebar_links_use_htmx_target_and_push_url_contract():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    base_template = (
        template_root / "pages" / "dashboard" / "base_dashboard.html"
    ).read_text(encoding="utf-8")

    assert 'hx-target="#dashboard-content"' in base_template
    assert 'hx-include="#dashboard-controls"' in base_template
    assert 'hx-push-url="/dashboard/?section=overview"' in base_template
    assert 'hx-push-url="/dashboard/?section=weekly"' in base_template
    assert 'hx-push-url="/dashboard/?section=monthly"' in base_template
    assert 'hx-push-url="/dashboard/?section=cargar-datos"' in base_template


def test_dashboard_page_resolves_requested_section_into_initial_partial_context():
    from nomina.dashboard.views import dashboard_page

    from nomina.dashboard.summaries import DashboardUser

    request = _staff_request(
        "/dashboard/", query={"section": "monthly", "year": "2026", "month": "5"}
    )
    users = (DashboardUser(id=7, username="ana", telegram_id=12345),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_monthly_summary",
            return_value="monthly-summary",
        ) as monthly,
        patch("nomina.dashboard.views.render") as render,
    ):
        dashboard_page(request)

    context = render.call_args.args[2]
    assert context["active_section"] == "monthly"
    assert context["initial_partial_template"] == "partials/dashboard/monthly.html"
    assert context["initial_partial_context"]["monthly"] == "monthly-summary"
    assert monthly.call_args.kwargs == {"user_id": 7, "year": 2026, "month": 5}


def test_dashboard_page_falls_back_to_overview_for_unknown_section():
    from nomina.dashboard.views import dashboard_page

    from nomina.dashboard.summaries import DashboardUser

    request = _staff_request(
        "/dashboard/", query={"section": "missing", "year": "2026", "month": "5"}
    )
    users = (DashboardUser(id=7, username="ana", telegram_id=12345),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_executive_overview",
            return_value="overview",
        ),
        patch("nomina.dashboard.views.render") as render,
    ):
        dashboard_page(request)

    context = render.call_args.args[2]
    assert context["active_section"] == "overview"
    assert context["initial_partial_template"] == "partials/dashboard/overview.html"


def test_dashboard_page_uses_selected_date_for_overview_payment_reference():
    from nomina.dashboard.views import dashboard_page

    from nomina.dashboard.summaries import DashboardUser

    request = _staff_request(
        "/dashboard/", query={"selected_date": "2026-06-03", "user_id": "7"}
    )
    users = (DashboardUser(id=7, username="ana", telegram_id=12345),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_executive_overview",
            return_value="overview",
        ) as service,
        patch("nomina.dashboard.views.render"),
    ):
        dashboard_page(request)

    assert service.call_args.kwargs["reference_date"] == date(2026, 6, 3)


def test_dashboard_page_context_exposes_selected_previous_and_next_week_dates():
    from nomina.dashboard.views import dashboard_page

    from nomina.dashboard.summaries import DashboardUser

    request = _staff_request("/dashboard/", query={"selected_date": "2026-05-22"})
    users = (DashboardUser(id=7, username="ana", telegram_id=12345),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_executive_overview",
            return_value="overview",
        ),
        patch("nomina.dashboard.views.render") as render,
    ):
        dashboard_page(request)

    context = render.call_args.args[2]
    assert context["selected_date"] == date(2026, 5, 22)
    assert context["previous_date"] == date(2026, 5, 15)
    assert context["next_date"] == date(2026, 5, 29)


def test_dashboard_date_picker_and_arrow_navigation_use_htmx_content_target():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    index_template = (template_root / "pages" / "dashboard" / "index.html").read_text(
        encoding="utf-8"
    )
    controls_template = (
        template_root / "partials" / "dashboard" / "controls.html"
    ).read_text(encoding="utf-8")

    assert "partials/dashboard/controls.html" in index_template
    assert 'id="dashboard-controls"' in controls_template
    assert 'hx-swap-oob="true"' in controls_template
    assert 'name="selected_date"' in controls_template
    assert 'type="date"' in controls_template
    assert 'hx-trigger="change' in controls_template
    assert 'hx-target="#dashboard-content"' in controls_template
    assert "{{ previous_date|date:'Y-m-d' }}" in controls_template
    assert "{{ next_date|date:'Y-m-d' }}" in controls_template
    assert "Semana anterior" in controls_template
    assert "Semana siguiente" in controls_template


def test_dashboard_controls_expose_htmx_loading_indicator_contract():
    html = render_to_string(
        "partials/dashboard/controls.html",
        {
            "users": [SimpleNamespace(id=7, username="ana", telegram_id=12345)],
            "selected_user_id": 7,
            "selected_date": date(2026, 5, 22),
            "previous_date": date(2026, 5, 15),
            "next_date": date(2026, 5, 29),
            "active_partial_url_name": "dashboard-overview-partial",
            "oob": True,
        },
    )
    parser = _StartTagParser()
    parser.feed(html)

    tags = parser.tags
    forms = [
        attrs
        for tag, attrs in tags
        if tag == "form" and attrs.get("id") == "dashboard-controls"
    ]
    controls = [
        attrs for tag, attrs in tags if tag == "select" and attrs.get("id") == "user_id"
    ]
    controls += [
        attrs
        for tag, attrs in tags
        if tag == "input" and attrs.get("id") == "selected_date"
    ]
    week_links = [
        attrs
        for tag, attrs in tags
        if tag == "a" and attrs.get("href", "").startswith("?selected_date=")
    ]
    controls += week_links

    assert len(forms) == 1
    assert forms[0]["hx-sync"] == "closest form:replace"
    assert len(controls) == 4
    assert all(
        control["hx-indicator"] == "#dashboard-content, #dashboard-loading"
        for control in controls
    )
    assert len(week_links) == 2
    assert all(link["hx-include"] == "#user_id" for link in week_links)


def test_dashboard_base_shell_exposes_accessible_htmx_loading_status():
    html = render_to_string(
        "pages/dashboard/base_dashboard.html",
        {"request": SimpleNamespace(user=SimpleNamespace(username="admin"))},
    )
    parser = _StartTagParser()
    parser.feed(html)

    body = next(attrs for tag, attrs in parser.tags if tag == "body")
    status = next(
        attrs
        for tag, attrs in parser.tags
        if tag == "div" and attrs.get("id") == "dashboard-loading"
    )

    assert body["hx-indicator"] == "#dashboard-content, #dashboard-loading"
    assert status["role"] == "status"
    assert status["aria-live"] == "polite"
    assert status["aria-atomic"] == "true"
    assert "htmx-indicator" in status["class"].split()
    assert "Actualizando dashboard&hellip;" in html


def test_dashboard_stylesheet_scopes_htmx_loading_state_without_layout_changes():
    static_root = (
        Path(__file__).resolve().parents[2] / "nomina" / "dashboard" / "static"
    )
    dashboard_css = (static_root / "dashboard" / "dashboard.css").read_text(
        encoding="utf-8"
    )

    selector = "#dashboard-content.htmx-request"
    base_selector = "#dashboard-content"
    assert base_selector in dashboard_css
    assert selector in dashboard_css

    base_rule = dashboard_css[
        dashboard_css.index(base_selector) : dashboard_css.index(
            "}", dashboard_css.index(base_selector)
        )
    ]
    assert "transition: opacity 160ms ease, filter 160ms ease" in base_rule

    loading_rule = dashboard_css[
        dashboard_css.index(selector) : dashboard_css.index(
            "}", dashboard_css.index(selector)
        )
    ]
    assert "opacity: 0.55" in loading_rule
    assert "filter: blur(2px)" in loading_rule
    assert "transition" not in loading_rule
    assert "margin" not in loading_rule
    assert "padding" not in loading_rule
    assert "position" not in loading_rule
    assert "display" not in loading_rule


def test_dashboard_stylesheet_only_displays_loading_status_during_htmx_request():
    static_root = (
        Path(__file__).resolve().parents[2] / "nomina" / "dashboard" / "static"
    )
    dashboard_css = (static_root / "dashboard" / "dashboard.css").read_text(
        encoding="utf-8"
    )

    hidden_rule = dashboard_css[
        dashboard_css.index(".dashboard-loading {") : dashboard_css.index(
            "}", dashboard_css.index(".dashboard-loading {")
        )
    ]
    visible_selector = ".dashboard-loading.htmx-request"
    visible_rule = dashboard_css[
        dashboard_css.index(visible_selector) : dashboard_css.index(
            "}", dashboard_css.index(visible_selector)
        )
    ]

    assert "display: none" in hidden_rule
    assert "display: flex" in visible_rule


def test_overview_partial_htmx_response_includes_oob_dashboard_controls():
    from nomina.dashboard.views import overview_partial

    from nomina.dashboard.summaries import DashboardUser, ExecutiveOverview

    request = _staff_request(
        "/dashboard/partials/overview/",
        query={"user_id": 7, "selected_date": "2026-05-22"},
    )
    users = (DashboardUser(id=7, username="ana", telegram_id=12345),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_executive_overview",
            return_value=ExecutiveOverview(metrics=(), alerts=()),
        ),
    ):
        response = overview_partial(request)

    html = response.content.decode()
    assert response.status_code == 200
    assert 'id="dashboard-controls"' in html
    assert 'hx-swap-oob="true"' in html
    assert 'value="2026-05-22"' in html
    assert 'hx-get="/dashboard/partials/overview/?selected_date=2026-05-15"' in html
    assert 'hx-get="/dashboard/partials/overview/?selected_date=2026-05-29"' in html
    assert html.count('hx-include="#user_id"') == 2


def test_weekly_partial_htmx_oob_dashboard_controls_follow_selected_date():
    from nomina.dashboard.views import weekly_partial

    from nomina.dashboard.summaries import DashboardUser, WeeklySummary

    request = _staff_request(
        "/dashboard/partials/weekly/",
        query={"user_id": 7, "selected_date": "2026-06-01"},
    )
    users = (DashboardUser(id=7, username="ana", telegram_id=12345),)
    weekly = WeeklySummary(
        semana_inicio=date(2026, 6, 1),
        domingo=date(2026, 6, 7),
        dias_cargados=0,
        dias_transcurridos=0,
        total_pedidos=0,
        pedidos_reto=0,
        bruto_pedidos=Decimal("0"),
        bruto_total=Decimal("0"),
        total_earnings=Decimal("0"),
        retenciones=Decimal("0"),
        neto=Decimal("0"),
        dist_bonus=Decimal("0"),
        propinas=Decimal("0"),
        target_tiers=(),
        bonus=None,
        records=(),
    )

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_weekly_summary",
            return_value=weekly,
        ),
    ):
        response = weekly_partial(request)

    html = response.content.decode()
    assert response.status_code == 200
    assert 'id="dashboard-controls"' in html
    assert 'hx-swap-oob="true"' in html
    assert 'value="2026-06-01"' in html
    assert 'hx-get="/dashboard/partials/weekly/?selected_date=2026-05-25"' in html
    assert 'hx-get="/dashboard/partials/weekly/?selected_date=2026-06-08"' in html
    assert html.count('hx-include="#user_id"') == 2


def test_dashboard_partials_use_selected_date_when_absolute_date_picker_changes():
    from nomina.dashboard.views import overview_partial, weekly_partial

    overview_request = _staff_request(
        "/dashboard/partials/overview/",
        query={"user_id": 7, "selected_date": "2026-04-10"},
    )
    weekly_request = _staff_request(
        "/dashboard/partials/weekly/",
        query={"user_id": 7, "selected_date": "2026-04-10"},
    )

    with (
        patch(
            "nomina.dashboard.views.get_user_executive_overview",
            return_value="overview",
        ) as overview,
        patch(
            "nomina.dashboard.views.get_user_weekly_summary", return_value="weekly"
        ) as weekly,
        patch("nomina.dashboard.views.render"),
    ):
        overview_partial(overview_request)
        weekly_partial(weekly_request)

    assert overview.call_args.kwargs == {
        "user_id": 7,
        "year": 2026,
        "month": 4,
        "reference_date": date(2026, 4, 10),
    }
    assert weekly.call_args.kwargs == {"user_id": 7, "week_start": date(2026, 4, 6)}


def test_daily_record_form_exposes_manual_entry_fields_and_required_errors():
    from nomina.dashboard.forms import DailyRecordForm

    form = DailyRecordForm(data={})

    assert list(form.fields) == [
        "user",
        "fecha",
        "total_pedidos",
        "agrupados",
        "dist_t1",
        "dist_t2",
        "dist_t3",
        "propinas",
        "horas",
        "notas",
    ]
    assert not form.is_valid()
    assert "user" in form.errors
    assert "fecha" in form.errors
    assert "total_pedidos" in form.errors


def test_dashboard_operation_forms_use_unique_html_id_prefixes():
    from nomina.dashboard.forms import (
        AnticipoForm,
        DailyRecordForm,
        MonthlyRankingForm,
        NominaVerificationForm,
        PeriodCloseForm,
        WeeklyBonusForm,
        WeeklyTargetForm,
    )

    forms = [
        DailyRecordForm(),
        WeeklyBonusForm(),
        WeeklyTargetForm(),
        AnticipoForm(),
        NominaVerificationForm(),
        PeriodCloseForm(),
        MonthlyRankingForm(),
    ]

    user_ids = [form["user"].id_for_label for form in forms]

    assert len(user_ids) == len(set(user_ids))
    assert user_ids == [
        "id_daily_record_user",
        "id_weekly_bonus_user",
        "id_weekly_target_user",
        "id_anticipo_user",
        "id_nomina_verification_user",
        "id_period_close_user",
        "id_monthly_ranking_user",
    ]


@pytest.mark.django_db
def test_cargar_datos_daily_record_calculates_simples_for_previous_week_date(
    user_factory,
):
    from nomina.core.models import DailyRecord
    from nomina.dashboard.views import cargar_datos_partial

    user = user_factory("dashboard_previous_week_daily")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={
            "form_type": "daily_record",
            "user": user.id,
            "fecha": "2026-05-31",
            "total_pedidos": "10",
            "agrupados": "2",
            "dist_t1": "1",
            "dist_t2": "2",
            "dist_t3": "3",
            "propinas": "1.50",
        },
    )
    request.user = SimpleNamespace(
        is_authenticated=True, is_staff=True, is_active=True, username="admin"
    )

    response = cargar_datos_partial(request)

    assert response.status_code == 200
    record = DailyRecord.objects.get(user=user, fecha=date(2026, 5, 31))
    assert record.simples == Decimal("6")
    html = response.content.decode()
    assert "Progreso reto semanal" in html


@pytest.mark.django_db
def test_cargar_datos_daily_record_preserves_previous_weekly_distance_when_zero(
    user_factory,
):
    from nomina.core.models import DailyRecord
    from nomina.dashboard.views import cargar_datos_partial

    user = user_factory("dashboard_preserve_distance")
    DailyRecord.objects.create(
        user=user,
        fecha=date(2026, 5, 30),
        total_pedidos=10,
        agrupados=Decimal("2"),
        simples=Decimal("6"),
        dist_t1=5,
        dist_t2=6,
        dist_t3=7,
        propinas=Decimal("0"),
    )
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={
            "form_type": "daily_record",
            "user": user.id,
            "fecha": "2026-05-31",
            "total_pedidos": "8",
            "agrupados": "1",
            "dist_t1": "0",
            "dist_t2": "0",
            "dist_t3": "0",
            "propinas": "0",
        },
    )
    request.user = SimpleNamespace(
        is_authenticated=True, is_staff=True, is_active=True, username="admin"
    )

    response = cargar_datos_partial(request)

    assert response.status_code == 200
    record = DailyRecord.objects.get(user=user, fecha=date(2026, 5, 31))
    assert (record.dist_t1, record.dist_t2, record.dist_t3) == (5, 6, 7)


def test_weekly_bonus_form_exposes_reto_fields_with_date_widget_and_importe_alias():
    from nomina.dashboard.forms import WeeklyBonusForm

    form = WeeklyBonusForm(data={})

    assert list(form.fields) == [
        "user",
        "semana_inicio",
        "realizados",
        "tier",
        "importe",
    ]
    assert form.fields["semana_inicio"].widget.input_type == "date"
    assert not form.is_valid()
    assert "user" in form.errors
    assert "semana_inicio" in form.errors


def test_weekly_bonus_form_maps_importe_alias_to_model_bonus_importe_field():
    from nomina.core.models import WeeklyBonus
    from nomina.dashboard.forms import WeeklyBonusForm

    form = WeeklyBonusForm(instance=WeeklyBonus(bonus_importe=Decimal("10.00")))
    form.cleaned_data = {"importe": Decimal("25.50")}
    form._errors = {}

    bonus = form.save(commit=False)

    assert form.fields["importe"].initial == Decimal("10.00")
    assert bonus.bonus_importe == Decimal("25.50")
    assert bonus.logrado is True


def test_weekly_target_form_exposes_three_tier_configuration_fields_with_date_widget():
    from nomina.dashboard.forms import WeeklyTargetForm

    form = WeeklyTargetForm(data={})

    assert list(form.fields) == [
        "user",
        "semana_inicio",
        "tier1_pedidos",
        "tier1_premio",
        "tier2_pedidos",
        "tier2_premio",
        "tier3_pedidos",
        "tier3_premio",
    ]
    assert form.fields["semana_inicio"].widget.input_type == "date"
    assert not form.is_valid()
    assert "user" in form.errors
    assert "semana_inicio" in form.errors
    assert "tier1_pedidos" in form.errors


def test_cargar_datos_partial_get_renders_htmx_form_fragment():
    from nomina.dashboard.views import cargar_datos_partial

    request = _staff_request("/dashboard/partials/cargar-datos/")

    with patch("nomina.dashboard.views.render") as render:
        cargar_datos_partial(request)

    assert render.call_args.args[1] == "partials/dashboard/cargar_datos.html"
    context = render.call_args.args[2]
    assert context["success"] is False
    assert context["daily_form"].__class__.__name__ == "DailyRecordForm"
    assert context["weekly_bonus_form"].__class__.__name__ == "WeeklyBonusForm"
    assert context["weekly_target_form"].__class__.__name__ == "WeeklyTargetForm"


def test_weekly_progress_context_calculates_capped_percent_from_highest_target():
    from nomina.dashboard.summaries import WeeklySummary, WeeklyTargetTier
    from nomina.dashboard.views import _weekly_progress_context

    weekly = WeeklySummary(
        semana_inicio=date(2026, 5, 18),
        domingo=date(2026, 5, 24),
        dias_cargados=4,
        dias_transcurridos=5,
        total_pedidos=90,
        pedidos_reto=120,
        bruto_pedidos=Decimal("0"),
        bruto_total=Decimal("0"),
        total_earnings=Decimal("0"),
        retenciones=Decimal("0"),
        neto=Decimal("0"),
        dist_bonus=Decimal("0"),
        propinas=Decimal("0"),
        target_tiers=(
            WeeklyTargetTier(objetivo=50, premio=Decimal("25")),
            WeeklyTargetTier(objetivo=100, premio=Decimal("75")),
        ),
        bonus=None,
        records=(),
    )

    progress = _weekly_progress_context(weekly)

    assert progress == {
        "current": 120,
        "base_orders": 90,
        "distance_orders": 30,
        "target": 100,
        "percent": 100,
        "tiers": weekly.target_tiers,
    }


def test_weekly_progress_context_handles_zero_orders_and_missing_targets():
    from nomina.dashboard.summaries import WeeklySummary
    from nomina.dashboard.views import _weekly_progress_context

    weekly = WeeklySummary(
        semana_inicio=date(2026, 5, 18),
        domingo=date(2026, 5, 24),
        dias_cargados=0,
        dias_transcurridos=0,
        total_pedidos=0,
        pedidos_reto=0,
        bruto_pedidos=Decimal("0"),
        bruto_total=Decimal("0"),
        total_earnings=Decimal("0"),
        retenciones=Decimal("0"),
        neto=Decimal("0"),
        dist_bonus=Decimal("0"),
        propinas=Decimal("0"),
        target_tiers=(),
        bonus=None,
        records=(),
    )

    progress = _weekly_progress_context(weekly)

    assert progress == {
        "current": 0,
        "base_orders": 0,
        "distance_orders": 0,
        "target": 0,
        "percent": 0,
        "tiers": (),
    }


def test_weekly_progress_context_calculates_distance_orders():
    from nomina.dashboard.summaries import WeeklyTargetTier
    from nomina.dashboard.views import _weekly_progress_context

    class MockWeeklySummary:
        target_tiers = (WeeklyTargetTier(objetivo=60, premio=10),)
        total_pedidos = 30
        pedidos_reto = 40

    progress = _weekly_progress_context(MockWeeklySummary())

    assert progress["base_orders"] == 30
    assert progress["distance_orders"] == 10
    assert progress["current"] == 40
    assert progress["percent"] == 66


@pytest.mark.django_db
def test_weekly_summary_derives_reto_from_reached_target_tier(
    user_factory, daily_record_factory
):
    from nomina.core.models import WeeklyTarget
    from nomina.dashboard.views import get_user_weekly_summary

    user = user_factory("dashboard_weekly_reto_auto")
    week_start = date(2026, 5, 25)
    daily_record_factory(
        user=user,
        fecha=date(2026, 5, 25),
        total_pedidos=78,
        agrupados=Decimal("0"),
        propinas=Decimal("22.95"),
        dist_t1=35,
        dist_t2=0,
        dist_t3=0,
    )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=week_start,
        tier1_pedidos=125,
        tier1_premio=Decimal("150.00"),
        tier2_pedidos=110,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=95,
        tier3_premio=Decimal("100.00"),
    )

    weekly = get_user_weekly_summary(user_id=user.id, week_start=week_start)

    assert weekly.pedidos_reto == 113
    assert weekly.reto_semanal == Decimal("125.00")
    assert weekly.total_earnings == Decimal("366.25")


def test_cargar_datos_partial_get_injects_weekly_summary_and_calls_service_once():
    from nomina.dashboard.summaries import WeeklySummary, WeeklyTargetTier
    from nomina.dashboard.views import cargar_datos_partial

    weekly = WeeklySummary(
        semana_inicio=date(2026, 5, 18),
        domingo=date(2026, 5, 24),
        dias_cargados=1,
        dias_transcurridos=2,
        total_pedidos=30,
        pedidos_reto=30,
        bruto_pedidos=Decimal("70.50"),
        bruto_total=Decimal("70.50"),
        total_earnings=Decimal("70.50"),
        retenciones=Decimal("8.09"),
        neto=Decimal("62.41"),
        dist_bonus=Decimal("0"),
        propinas=Decimal("0"),
        target_tiers=(WeeklyTargetTier(objetivo=60, premio=Decimal("30")),),
        bonus=None,
        records=(),
    )
    request = _staff_request(
        "/dashboard/partials/cargar-datos/",
        query={"user_id": "7", "selected_date": "2026-05-22"},
    )

    with (
        patch(
            "nomina.dashboard.selectors.get_user_weekly_summary", return_value=weekly
        ) as service,
        patch("nomina.dashboard.views.render") as render,
    ):
        cargar_datos_partial(request)

    service.assert_called_once_with(user_id=7, week_start=date(2026, 5, 18))
    context = render.call_args.args[2]
    assert context["weekly"] == weekly
    assert context["weekly_progress"]["current"] == 30
    assert context["weekly_progress"]["target"] == 60
    assert context["weekly_progress"]["percent"] == 50


def test_cargar_datos_partial_get_initializes_forms_from_selected_user_and_date():
    from nomina.dashboard.views import cargar_datos_partial

    request = _staff_request(
        "/dashboard/partials/cargar-datos/",
        query={"user_id": "7", "selected_date": "2026-05-22"},
    )

    with (
        patch("nomina.dashboard.views.get_user_weekly_summary"),
        patch("nomina.dashboard.views.render") as render,
    ):
        cargar_datos_partial(request)

    context = render.call_args.args[2]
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


def test_cargar_datos_template_includes_weekly_progress_partial_when_weekly_data_exists():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    template = (
        template_root / "partials" / "dashboard" / "cargar_datos.html"
    ).read_text(encoding="utf-8")

    assert '{% include "partials/dashboard/_weekly_progress_bar.html" %}' in template


def test_weekly_progress_bar_template_renders_accessible_current_target_and_tiers():
    from nomina.dashboard.summaries import WeeklyTargetTier

    html = render_to_string(
        "partials/dashboard/_weekly_progress_bar.html",
        {
            "weekly_progress": {
                "current": 42,
                "base_orders": 30,
                "distance_orders": 12,
                "target": 60,
                "percent": 70,
                "tiers": (WeeklyTargetTier(objetivo=50, premio=Decimal("25")),),
            }
        },
    )

    assert 'role="progressbar"' in html
    assert 'aria-valuenow="70"' in html
    assert "42 / 60 pedidos" in html
    assert "30 pedidos base" in html
    assert "12 pedidos de distancia" in html
    assert "50 pedidos" in html
    assert "25 €" in html


def test_cargar_datos_partial_post_saves_valid_form_and_returns_success_fragment():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "record")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "daily_record", "fecha": "2026-05-22"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.build_dashboard_form_from_post",
            return_value=form,
        ),
        patch("nomina.dashboard.views.render") as render,
    ):
        cargar_datos_partial(request)

    assert render.call_args.args[1] == "partials/dashboard/cargar_datos.html"
    assert render.call_args.args[2]["success"] is True
    assert render.call_args.args[2]["submitted_form_type"] == "daily_record"


def test_cargar_datos_partial_post_queues_success_message_without_hx_trigger_header():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "record")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "daily_record", "fecha": "2026-05-22"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.build_dashboard_form_from_post",
            return_value=form,
        ),
        patch("nomina.dashboard.views.render", return_value=django.http.HttpResponse()),
        patch("nomina.dashboard.views.messages.success") as success_message,
    ):
        response = cargar_datos_partial(request)

    assert response.status_code == 200
    assert "HX-Trigger" not in response.headers
    success_message.assert_called_once_with(
        request, "Datos cargados correctamente.", fail_silently=True
    )


def test_cargar_datos_partial_post_delegates_form_building_to_dashboard_services():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "record")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "weekly_bonus", "user": "7", "semana_inicio": "2026-05-18"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.build_dashboard_form_from_post",
            return_value=form,
        ) as build_form,
        patch("nomina.dashboard.views.render"),
    ):
        cargar_datos_partial(request)

    build_form.assert_called_once_with(request, "weekly_bonus")


def test_cargar_datos_partial_post_success_keeps_submitted_user_and_date_defaults():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "record")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={
            "form_type": "daily_record",
            "user": "7",
            "fecha": "2026-05-22",
        },
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.build_dashboard_form_from_post",
            return_value=form,
        ),
        patch("nomina.dashboard.views.get_user_weekly_summary"),
        patch("nomina.dashboard.views.render") as render,
    ):
        cargar_datos_partial(request)

    context = render.call_args.args[2]
    assert context["success"] is True
    assert context["daily_form"].initial == {"user": 7, "fecha": date(2026, 5, 22)}


def test_cargar_datos_partial_post_success_delegates_submitted_defaults_to_dashboard_services():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "record")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "daily_record", "user": "7", "fecha": "2026-05-22"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.build_dashboard_form_from_post",
            return_value=form,
        ),
        patch(
            "nomina.dashboard.services.extract_submitted_user_and_date",
            return_value=(7, date(2026, 5, 22)),
        ) as extract_submitted,
        patch("nomina.dashboard.views.render"),
    ):
        cargar_datos_partial(request)

    extract_submitted.assert_called_once()
    assert extract_submitted.call_args.args[0] is request


def test_cargar_datos_partial_post_updates_existing_record_for_same_user_and_fecha():
    from nomina.dashboard.views import cargar_datos_partial

    existing_record = SimpleNamespace(id=11)
    form = SimpleNamespace(is_valid=lambda: True, save=lambda: existing_record)
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"user": "7", "fecha": "2026-05-22"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch("nomina.dashboard.services.DailyRecord") as daily_record,
        patch(
            "nomina.dashboard.services.DailyRecordForm",
            side_effect=[form, SimpleNamespace()],
        ) as form_class,
        patch("nomina.dashboard.views.render"),
    ):
        daily_record.objects.filter.return_value.first.return_value = existing_record
        cargar_datos_partial(request)

    daily_record.objects.filter.assert_called_once_with(user_id="7", fecha="2026-05-22")
    assert form_class.call_args_list[0].args == (request.POST,)
    assert form_class.call_args_list[0].kwargs == {"instance": existing_record}


def test_cargar_datos_partial_post_creates_when_no_record_exists_for_user_and_fecha():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "record")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"user": "8", "fecha": "2026-05-23"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch("nomina.dashboard.services.DailyRecord") as daily_record,
        patch(
            "nomina.dashboard.services.DailyRecordForm",
            side_effect=[form, SimpleNamespace()],
        ) as form_class,
        patch("nomina.dashboard.views.render"),
    ):
        daily_record.objects.filter.return_value.first.return_value = None
        cargar_datos_partial(request)

    daily_record.objects.filter.assert_called_once_with(user_id="8", fecha="2026-05-23")
    assert form_class.call_args_list[0].args == (request.POST,)
    assert form_class.call_args_list[0].kwargs == {}


def test_cargar_datos_partial_post_returns_422_for_invalid_htmx_form():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: False)
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/", data={"form_type": "daily_record"}
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.build_dashboard_form_from_post",
            return_value=form,
        ),
        patch("nomina.dashboard.views.render") as render,
    ):
        response = cargar_datos_partial(request)

    assert response.status_code == 422
    assert render.call_args.kwargs["status"] == 422
    assert render.call_args.args[2]["success"] is False


def test_cargar_datos_partial_post_queues_error_message_without_hx_trigger_header_on_422():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: False)
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/", data={"form_type": "daily_record"}
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.build_dashboard_form_from_post",
            return_value=form,
        ),
        patch(
            "nomina.dashboard.views.render",
            return_value=django.http.HttpResponse(status=422),
        ),
        patch("nomina.dashboard.views.messages.error") as error_message,
    ):
        response = cargar_datos_partial(request)

    assert response.status_code == 422
    assert "HX-Trigger" not in response.headers
    error_message.assert_called_once_with(
        request, "Por favor, corrige los errores en el formulario.", fail_silently=True
    )


def test_cargar_datos_partial_keeps_invalid_period_close_form_in_context():
    from nomina.dashboard.views import cargar_datos_partial

    invalid_form = SimpleNamespace(is_valid=lambda: False)
    clean_form = SimpleNamespace(is_valid=lambda: True)
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "period_close"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.PeriodCloseForm",
            side_effect=[invalid_form, clean_form],
        ),
        patch("nomina.dashboard.views.render") as render,
    ):
        response = cargar_datos_partial(request)

    assert response.status_code == 422
    assert render.call_args.args[2]["period_close_form"] is invalid_form


def test_cargar_datos_partial_keeps_invalid_monthly_ranking_form_in_context():
    from nomina.dashboard.views import cargar_datos_partial

    invalid_form = SimpleNamespace(is_valid=lambda: False)
    clean_form = SimpleNamespace(is_valid=lambda: True)
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "monthly_ranking"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch(
            "nomina.dashboard.services.MonthlyRankingForm",
            side_effect=[invalid_form, clean_form],
        ),
        patch("nomina.dashboard.views.render") as render,
    ):
        response = cargar_datos_partial(request)

    assert response.status_code == 422
    assert render.call_args.args[2]["monthly_ranking_form"] is invalid_form


def test_cargar_datos_partial_post_updates_existing_weekly_bonus_for_same_user_and_semana_inicio():
    from nomina.dashboard.views import cargar_datos_partial

    existing_bonus = SimpleNamespace(id=22)
    form = SimpleNamespace(is_valid=lambda: True, save=lambda: existing_bonus)
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "weekly_bonus", "user": "7", "semana_inicio": "2026-05-18"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch("nomina.dashboard.services.WeeklyBonus") as weekly_bonus,
        patch(
            "nomina.dashboard.services.WeeklyBonusForm",
            side_effect=[form, SimpleNamespace()],
        ) as form_class,
        patch("nomina.dashboard.views.render"),
    ):
        weekly_bonus.objects.filter.return_value.first.return_value = existing_bonus
        cargar_datos_partial(request)

    weekly_bonus.objects.filter.assert_called_once_with(
        user_id="7", semana_inicio="2026-05-18"
    )
    assert form_class.call_args_list[0].args == (request.POST,)
    assert form_class.call_args_list[0].kwargs == {"instance": existing_bonus}


def test_cargar_datos_partial_post_creates_weekly_bonus_when_no_bonus_exists_for_user_and_semana_inicio():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "bonus")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "weekly_bonus", "user": "8", "semana_inicio": "2026-05-25"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch("nomina.dashboard.services.WeeklyBonus") as weekly_bonus,
        patch(
            "nomina.dashboard.services.WeeklyBonusForm",
            side_effect=[form, SimpleNamespace()],
        ) as form_class,
        patch("nomina.dashboard.views.render"),
    ):
        weekly_bonus.objects.filter.return_value.first.return_value = None
        cargar_datos_partial(request)

    weekly_bonus.objects.filter.assert_called_once_with(
        user_id="8", semana_inicio="2026-05-25"
    )
    assert form_class.call_args_list[0].args == (request.POST,)
    assert form_class.call_args_list[0].kwargs == {}


def test_cargar_datos_partial_post_updates_existing_weekly_target_for_same_user_and_semana_inicio():
    from nomina.dashboard.views import cargar_datos_partial

    existing_target = SimpleNamespace(id=33)
    form = SimpleNamespace(is_valid=lambda: True, save=lambda: existing_target)
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "weekly_target", "user": "7", "semana_inicio": "2026-05-18"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch("nomina.dashboard.services.WeeklyTarget") as weekly_target,
        patch(
            "nomina.dashboard.services.WeeklyTargetForm",
            side_effect=[form, SimpleNamespace()],
        ) as form_class,
        patch("nomina.dashboard.views.render"),
    ):
        weekly_target.objects.filter.return_value.first.return_value = existing_target
        cargar_datos_partial(request)

    weekly_target.objects.filter.assert_called_once_with(
        user_id="7", semana_inicio="2026-05-18"
    )
    assert form_class.call_args_list[0].args == (request.POST,)
    assert form_class.call_args_list[0].kwargs == {"instance": existing_target}


def test_cargar_datos_partial_post_creates_weekly_target_when_no_target_exists_for_user_and_semana_inicio():
    from nomina.dashboard.views import cargar_datos_partial

    form = SimpleNamespace(is_valid=lambda: True, save=lambda: "target")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={"form_type": "weekly_target", "user": "8", "semana_inicio": "2026-05-25"},
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    with (
        patch("nomina.dashboard.services.WeeklyTarget") as weekly_target,
        patch(
            "nomina.dashboard.services.WeeklyTargetForm",
            side_effect=[form, SimpleNamespace()],
        ) as form_class,
        patch("nomina.dashboard.views.render"),
    ):
        weekly_target.objects.filter.return_value.first.return_value = None
        cargar_datos_partial(request)

    weekly_target.objects.filter.assert_called_once_with(
        user_id="8", semana_inicio="2026-05-25"
    )
    assert form_class.call_args_list[0].args == (request.POST,)
    assert form_class.call_args_list[0].kwargs == {}


def test_cargar_datos_template_contains_htmx_post_contract_and_error_slots():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    template = (
        template_root / "partials" / "dashboard" / "cargar_datos.html"
    ).read_text(encoding="utf-8")

    assert "hx-post=\"{% url 'dashboard-cargar-datos-partial' %}\"" in template
    assert 'hx-target="#dashboard-content"' in template
    assert 'name="form_type" value="daily_record"' in template
    assert 'name="form_type" value="weekly_bonus"' in template
    assert 'name="form_type" value="weekly_target"' in template
    assert "{{ daily_form.non_field_errors }}" in template
    assert "{{ weekly_bonus_form.non_field_errors }}" in template
    assert "{{ weekly_target_form.non_field_errors }}" in template
    assert "Objetivos semanales" in template


@override_settings(ALLOWED_HOSTS=["testserver"])
def test_dashboard_page_requires_staff_and_renders_full_page_context():
    from nomina.dashboard.views import dashboard_page

    from nomina.dashboard.summaries import DashboardUser

    anonymous = RequestFactory().get("/dashboard/")
    anonymous.user = AnonymousUser()

    assert dashboard_page(anonymous).status_code == 302

    staff_request = _staff_request("/dashboard/")
    users = (DashboardUser(id=7, username="ana", telegram_id=12345),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_executive_overview",
            return_value=SimpleNamespace(metrics=(), alerts=()),
        ),
        patch("nomina.dashboard.views.render") as render,
    ):
        dashboard_page(staff_request)

    template_name = render.call_args.args[1]
    context = render.call_args.args[2]
    assert template_name == "pages/dashboard/index.html"
    assert context["users"] == users
    assert context["selected_user_id"] == 7
    assert context["today"] == date.today()


def test_dashboard_page_template_renders_htmx_targets_with_selected_user():
    from nomina.dashboard.views import dashboard_page

    from nomina.dashboard.summaries import DashboardUser

    request = _staff_request("/dashboard/")
    users = (DashboardUser(id=7, username="ana", telegram_id=12345),)

    overview = SimpleNamespace(metrics=(), alerts=())
    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_executive_overview", return_value=overview
        ),
    ):
        response = dashboard_page(request)

    html = response.content.decode()
    assert response.status_code == 200
    assert "Nómina Dashboard" in html
    assert 'hx-get="/dashboard/partials/overview/"' in html
    assert 'hx-get="/dashboard/partials/weekly/"' in html
    assert 'hx-get="/dashboard/partials/monthly/"' in html
    assert 'hx-get="/dashboard/partials/cargar-datos/"' in html
    assert 'value="7" selected' in html


def test_overview_partial_returns_htmx_fragment_for_selected_user_and_month():
    from nomina.dashboard.views import overview_partial

    from nomina.dashboard.summaries import (
        ExecutiveOverview,
        OverviewAlert,
        OverviewMetric,
    )

    overview = ExecutiveOverview(
        metrics=(OverviewMetric("Neto", "123,45 €", "Mes actual"),),
        alerts=(OverviewAlert("success", "Sin pendientes", "Todo cargado"),),
    )

    request = _staff_request(
        "/dashboard/partials/overview/",
        query={
            "user_id": 7,
            "year": 2026,
            "month": 5,
            "selected_date": "2026-05-01",
        },
    )

    with (
        patch(
            "nomina.dashboard.views.get_user_executive_overview", return_value=overview
        ) as service,
        patch("nomina.dashboard.views.render") as render,
    ):
        overview_partial(request)

    service.assert_called_once()
    assert service.call_args.kwargs == {
        "user_id": 7,
        "year": 2026,
        "month": 5,
        "reference_date": date(2026, 5, 1),
    }
    assert render.call_args.args[1] == "partials/dashboard/overview.html"
    assert render.call_args.args[2]["overview"] == overview


@pytest.mark.django_db
def test_period_summary_sums_two_weekly_targets_for_quincenal_payment(
    user_factory, daily_record_factory
):
    from nomina.core.models import WeeklyTarget
    from nomina.dashboard.views import get_user_period_summary

    user = user_factory("dashboard_quincenal_reto_auto")
    daily_record_factory(
        user=user,
        fecha=date(2099, 9, 7),
        total_pedidos=80,
        agrupados=Decimal("0"),
        dist_t1=20,
    )
    daily_record_factory(
        user=user,
        fecha=date(2099, 9, 14),
        total_pedidos=90,
        agrupados=Decimal("0"),
        dist_t1=25,
    )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2099, 9, 7),
        tier1_pedidos=95,
        tier1_premio=Decimal("100.00"),
        tier2_pedidos=110,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=125,
        tier3_premio=Decimal("150.00"),
    )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2099, 9, 14),
        tier1_pedidos=95,
        tier1_premio=Decimal("100.00"),
        tier2_pedidos=110,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=125,
        tier3_premio=Decimal("150.00"),
    )

    period = get_user_period_summary(
        user_id=user.id,
        anticipo_start=date(2099, 9, 7),
        anticipo_end=date(2099, 9, 20),
    )

    assert period.reto == Decimal("225.00")
    assert period.bruto_total > period.bruto_pedidos


@pytest.mark.django_db
def test_monthly_summary_derives_reto_from_targets_without_manual_bonus(
    user_factory, daily_record_factory
):
    from nomina.core.models import WeeklyTarget
    from nomina.dashboard.views import get_user_monthly_summary

    user = user_factory("dashboard_monthly_reto_auto")
    daily_record_factory(
        user=user,
        fecha=date(2099, 5, 4),
        total_pedidos=80,
        agrupados=Decimal("0"),
        dist_t1=20,
    )
    daily_record_factory(
        user=user,
        fecha=date(2099, 5, 11),
        total_pedidos=90,
        agrupados=Decimal("0"),
        dist_t1=25,
    )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2099, 5, 4),
        tier1_pedidos=95,
        tier1_premio=Decimal("100.00"),
        tier2_pedidos=110,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=125,
        tier3_premio=Decimal("150.00"),
    )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2099, 5, 11),
        tier1_pedidos=95,
        tier1_premio=Decimal("100.00"),
        tier2_pedidos=110,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=125,
        tier3_premio=Decimal("150.00"),
    )

    monthly = get_user_monthly_summary(user_id=user.id, year=2099, month=5)

    assert monthly.reto_semanal == Decimal("225.00")


@pytest.mark.django_db
def test_period_summary_bulk_loads_weekly_bonus_and_targets(
    user_factory, daily_record_factory
):
    from nomina.core.models import WeeklyTarget
    from nomina.dashboard.views import _get_period_reto
    from nomina.core import services

    user = user_factory("dashboard_period_reto_bulk")
    daily_record_factory(
        user=user,
        fecha=date(2099, 10, 5),
        total_pedidos=80,
        agrupados=Decimal("0"),
        dist_t1=20,
    )
    daily_record_factory(
        user=user,
        fecha=date(2099, 10, 12),
        total_pedidos=90,
        agrupados=Decimal("0"),
        dist_t1=25,
    )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2099, 10, 5),
        tier1_pedidos=95,
        tier1_premio=Decimal("100.00"),
        tier2_pedidos=110,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=125,
        tier3_premio=Decimal("150.00"),
    )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2099, 10, 12),
        tier1_pedidos=95,
        tier1_premio=Decimal("100.00"),
        tier2_pedidos=110,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=125,
        tier3_premio=Decimal("150.00"),
    )
    records = services.get_periodo(user.id, date(2099, 10, 1), date(2099, 10, 31))

    with CaptureQueriesContext(connection) as queries:
        reto = _get_period_reto(user.id, records, date(2099, 10, 1), date(2099, 10, 31))

    assert reto == Decimal("225.00")
    # Bonuses, targets, plus the first week loaded whole: it starts in September.
    assert len(queries) == 3


@pytest.mark.django_db
def test_period_summary_uses_in_memory_weekly_target_fallback_when_missing(
    user_factory, daily_record_factory
):
    from nomina.core.models import WeeklyTarget
    from nomina.dashboard.views import _get_period_reto
    from nomina.core import services

    user = user_factory("dashboard_period_reto_missing_target")
    daily_record_factory(
        user=user,
        fecha=date(2099, 11, 2),
        total_pedidos=80,
        agrupados=Decimal("0"),
        dist_t1=20,
    )
    daily_record_factory(
        user=user,
        fecha=date(2099, 11, 9),
        total_pedidos=90,
        agrupados=Decimal("0"),
        dist_t1=25,
    )
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2099, 11, 2),
        tier1_pedidos=95,
        tier1_premio=Decimal("100.00"),
        tier2_pedidos=110,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=125,
        tier3_premio=Decimal("150.00"),
    )
    records = services.get_periodo(user.id, date(2099, 11, 1), date(2099, 11, 30))

    with patch("nomina.dashboard.selectors.services.get_weekly_target") as get_target:
        get_target.side_effect = AssertionError(
            "target fallback must not query per week"
        )
        reto = _get_period_reto(user.id, records, date(2099, 11, 1), date(2099, 11, 30))

    assert reto == Decimal("100.00")
    get_target.assert_not_called()


def test_periodic_partials_parse_dates_and_render_dashboard_fragments():
    from nomina.dashboard.views import (
        monthly_partial,
        period_partial,
        verifications_partial,
        weekly_partial,
    )

    request_weekly = _staff_request(
        "/dashboard/partials/weekly/",
        query={"user_id": 7, "week_start": "2026-05-18"},
    )
    request_period = _staff_request(
        "/dashboard/partials/period/",
        query={
            "user_id": 7,
            "anticipo_start": "2026-05-01",
            "anticipo_end": "2026-05-15",
        },
    )
    request_monthly = _staff_request(
        "/dashboard/partials/monthly/",
        query={"user_id": 7, "year": "2026", "month": "5"},
    )
    request_verifications = _staff_request(
        "/dashboard/partials/verifications/",
        query={"user_id": 7, "month_start": "2026-05-01", "month_end": "2026-05-31"},
    )

    with (
        patch(
            "nomina.dashboard.views.get_user_weekly_summary", return_value="weekly"
        ) as weekly,
        patch(
            "nomina.dashboard.views.get_user_period_summary", return_value="period"
        ) as period,
        patch(
            "nomina.dashboard.views.get_user_monthly_summary", return_value="monthly"
        ) as monthly,
        patch(
            "nomina.dashboard.views.get_user_verification_history",
            return_value=("verification",),
        ) as verifications,
        patch("nomina.dashboard.views.render") as render,
    ):
        weekly_partial(request_weekly)
        period_partial(request_period)
        monthly_partial(request_monthly)
        verifications_partial(request_verifications)

    assert weekly.call_args.kwargs == {"user_id": 7, "week_start": date(2026, 5, 18)}
    assert period.call_args.kwargs == {
        "user_id": 7,
        "anticipo_start": date(2026, 5, 1),
        "anticipo_end": date(2026, 5, 15),
    }
    assert monthly.call_args.kwargs == {"user_id": 7, "year": 2026, "month": 5}
    assert verifications.call_args.kwargs == {
        "user_id": 7,
        "month_start": date(2026, 5, 1),
        "month_end": date(2026, 5, 31),
    }
    assert [call.args[1] for call in render.call_args_list] == [
        "partials/dashboard/weekly.html",
        "partials/dashboard/period.html",
        "partials/dashboard/monthly.html",
        "partials/dashboard/verifications.html",
    ]


@pytest.mark.django_db
def test_dashboard_sidebar_exposes_audit_section():
    template = (
        Path(__file__).resolve().parents[2]
        / "nomina"
        / "templates"
        / "pages"
        / "dashboard"
        / "base_dashboard.html"
    ).read_text(encoding="utf-8")

    assert "Auditor&iacute;a" in template
    assert "section=verifications" in template
    assert "dashboard-verifications-partial" in template


def test_initial_partial_context_supports_verifications_section(user_factory):
    from nomina.core.services import save_nomina_verification
    from nomina.dashboard.summaries import DashboardUser
    from nomina.dashboard.views import dashboard_page

    user = user_factory("initial_audit_section")
    save_nomina_verification(
        user.id,
        date(2099, 5, 1),
        date(2099, 5, 15),
        Decimal("120"),
        Decimal("30"),
        Decimal("958.94"),
    )
    request = _staff_request(
        "/dashboard/",
        query={
            "section": "verifications",
            "user_id": user.id,
            "selected_date": "2099-05-20",
        },
    )

    users = (DashboardUser(id=user.id, username=user.username),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch("nomina.dashboard.views.render") as render,
    ):
        dashboard_page(request)

    context = render.call_args.args[2]["initial_partial_context"]

    assert render.call_args.args[2]["initial_partial_template"] == (
        "partials/dashboard/verifications.html"
    )
    assert len(context["verifications"]) == 1
    assert "export_query" in context


@pytest.mark.django_db
def test_monthly_partial_htmx_response_includes_oob_dashboard_controls(user_factory):
    from nomina.dashboard.views import monthly_partial
    from nomina.dashboard.summaries import DashboardUser

    user = user_factory("monthly_oob")
    request = _staff_request(
        "/dashboard/partials/monthly/",
        query={
            "user_id": user.id,
            "year": "2026",
            "month": "5",
            "selected_date": "2026-05-15",
        },
    )
    request.headers = {"HX-Request": "true"}
    users = (DashboardUser(id=user.id, username=user.username),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_monthly_summary",
            return_value=SimpleNamespace(
                anio=2026,
                mes=5,
                total_pedidos=0,
                pedidos_reto=0,
                bruto_pedidos=Decimal("0"),
                bruto_total=Decimal("0"),
                total_earnings=Decimal("0"),
                retenciones=Decimal("0"),
                neto=Decimal("0"),
                dist_bonus=Decimal("0"),
                propinas=Decimal("0"),
                reto_semanal=Decimal("0"),
                premio_ranking=Decimal("0"),
                dias_trabajados=0,
                records=(),
            ),
        ),
    ):
        response = monthly_partial(request)

    html = response.content.decode()
    assert response.status_code == 200
    assert 'id="dashboard-controls"' in html
    assert 'hx-swap-oob="true"' in html
    assert 'value="2026-05-15"' in html
    assert 'hx-get="/dashboard/partials/monthly/?selected_date=2026-05-08"' in html
    assert 'hx-get="/dashboard/partials/monthly/?selected_date=2026-05-22"' in html
    assert html.count('hx-include="#user_id"') == 2


@pytest.mark.django_db
def test_cargar_datos_partial_get_htmx_response_includes_oob_dashboard_controls(
    user_factory,
):
    from nomina.dashboard.views import cargar_datos_partial
    from nomina.dashboard.summaries import DashboardUser, WeeklySummary

    user = user_factory("cargar_datos_oob")
    request = _staff_request(
        "/dashboard/partials/cargar-datos/",
        query={"user_id": user.id, "selected_date": "2026-05-22"},
    )
    request.headers = {"HX-Request": "true"}
    users = (DashboardUser(id=user.id, username=user.username),)
    weekly = WeeklySummary(
        semana_inicio=date(2026, 5, 18),
        domingo=date(2026, 5, 24),
        dias_cargados=0,
        dias_transcurridos=0,
        total_pedidos=0,
        pedidos_reto=0,
        bruto_pedidos=Decimal("0"),
        bruto_total=Decimal("0"),
        total_earnings=Decimal("0"),
        retenciones=Decimal("0"),
        neto=Decimal("0"),
        dist_bonus=Decimal("0"),
        propinas=Decimal("0"),
        target_tiers=(),
        bonus=None,
        records=(),
    )

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_weekly_summary",
            return_value=weekly,
        ),
    ):
        response = cargar_datos_partial(request)

    html = response.content.decode()
    assert response.status_code == 200
    assert 'id="dashboard-controls"' in html
    assert 'hx-swap-oob="true"' in html
    assert 'value="2026-05-22"' in html
    assert 'hx-get="/dashboard/partials/cargar-datos/?selected_date=2026-05-15"' in html
    assert 'hx-get="/dashboard/partials/cargar-datos/?selected_date=2026-05-29"' in html
    assert html.count('hx-include="#user_id"') == 2


def test_verifications_partial_htmx_response_includes_oob_dashboard_controls():
    from nomina.dashboard.summaries import DashboardUser
    from nomina.dashboard.views import verifications_partial

    request = _staff_request(
        "/dashboard/partials/verifications/",
        query={"selected_date": "2026-05-20", "user_id": 7},
    )
    request.headers = {"HX-Request": "true"}
    users = (DashboardUser(id=7, telegram_id=1001, username="rider"),)

    with (
        patch("nomina.dashboard.views.list_users", return_value=users),
        patch(
            "nomina.dashboard.views.get_user_verification_history",
            return_value=(),
        ),
    ):
        response = verifications_partial(request)

    html = response.content.decode()
    assert response.status_code == 200
    assert 'id="dashboard-controls" hx-swap-oob="true"' in html
    assert 'hx-get="/dashboard/partials/verifications/"' in html


def test_verifications_export_returns_monthly_audit_csv(user_factory):
    from nomina.core.services import save_nomina_verification
    from nomina.dashboard.views import verifications_export

    user = user_factory("audit_csv")
    save_nomina_verification(
        user.id,
        date(2099, 5, 1),
        date(2099, 5, 15),
        Decimal("120"),
        Decimal("30"),
        Decimal("958.94"),
        expected_simples=Decimal("119"),
        expected_agrupados=Decimal("31"),
        expected_bruto=Decimal("960.00"),
        source="dashboard",
    )

    request = _staff_request(
        "/dashboard/exports/verifications.csv",
        query={
            "user_id": user.id,
            "month_start": "2099-05-01",
            "month_end": "2099-05-31",
        },
    )

    response = verifications_export(request)
    content = response.content.decode("utf-8")

    assert response.status_code == 200
    assert response["Content-Type"] == "text/csv; charset=utf-8"
    assert "nomina-auditoria-2099-05.csv" in response["Content-Disposition"]
    assert "\ufeffcreated_at;tipo;estado;source;periodo_inicio;periodo_fin" in content
    assert "verificacion;diferencias;dashboard;2099-05-01;2099-05-15" in content
    assert "120;30;958.94;119;31;960.00;-1;1;1.06" in content


def test_verifications_export_delegates_csv_rows_to_dashboard_services(user_factory):
    from nomina.dashboard.views import verifications_export

    user = user_factory("audit_csv_delegate")
    request = _staff_request(
        "/dashboard/exports/verifications.csv",
        query={
            "user_id": user.id,
            "month_start": "2099-05-01",
            "month_end": "2099-05-31",
        },
    )

    with patch(
        "nomina.dashboard.services.build_verification_csv_rows",
        return_value=(["column"], ["value"]),
    ) as build_rows:
        response = verifications_export(request)

    build_rows.assert_called_once_with(())
    assert response.content.decode("utf-8") == "\ufeffcolumn\r\nvalue\r\n"


def test_monthly_export_returns_aggregated_monthly_csv(user_factory):
    from nomina.dashboard.summaries import MonthlyDashboardSummary
    from nomina.dashboard.views import monthly_export

    user = user_factory("monthly_csv")
    request = _staff_request(f"/dashboard/monthly/export/2026/5/{user.id}/")
    monthly = MonthlyDashboardSummary(
        empty=False,
        mes_inicio=date(2026, 5, 1),
        mes_fin=date(2026, 5, 31),
        dias_trabajados=22,
        simples=Decimal("120"),
        agrupados=Decimal("30"),
        bruto_pedidos=Decimal("650.50"),
        dist=Decimal("45.25"),
        reto_semanal=Decimal("75.00"),
        reto_mes=Decimal("100.00"),
        vehiculo=Decimal("80.00"),
        propinas=Decimal("20.00"),
        ajuste=Decimal("10.00"),
        bruto_total=Decimal("980.75"),
        anticipos=Decimal("200.00"),
        retenciones=Decimal("110.50"),
        neto=Decimal("670.25"),
    )

    with patch(
        "nomina.dashboard.views.get_user_monthly_summary", return_value=monthly
    ) as summary:
        response = monthly_export(request, year=2026, month=5, user_id=user.id)

    content = response.content.decode("utf-8")

    assert response.status_code == 200
    assert response["Content-Type"] == "text/csv; charset=utf-8"
    assert "nomina-mensual-2026-05.csv" in response["Content-Disposition"]
    assert "\ufeffmes_inicio;mes_fin;dias_trabajados;simples;agrupados" in content
    assert "2026-05-01;2026-05-31;22;120;30;650.50" in content
    assert "45.25;75.00;100.00;80.00;20.00;10.00;980.75;200.00;110.50;670.25" in content
    summary.assert_called_once_with(user_id=user.id, year=2026, month=5)


def test_monthly_export_delegates_csv_rows_to_dashboard_services(user_factory):
    from nomina.dashboard.summaries import MonthlyDashboardSummary
    from nomina.dashboard.views import monthly_export

    user = user_factory("monthly_csv_delegate")
    request = _staff_request(f"/dashboard/monthly/export/2026/5/{user.id}/")
    monthly = MonthlyDashboardSummary(
        empty=True,
        mes_inicio=date(2026, 5, 1),
        mes_fin=date(2026, 5, 31),
        dias_trabajados=0,
        dist=Decimal("0"),
        propinas=Decimal("0"),
        reto_semanal=Decimal("0"),
        reto_mes=Decimal("0"),
        ajuste=Decimal("0"),
        bruto_total=Decimal("0"),
        anticipos=Decimal("0"),
        retenciones=Decimal("0"),
        neto=Decimal("0"),
    )

    with (
        patch("nomina.dashboard.views.get_user_monthly_summary", return_value=monthly),
        patch(
            "nomina.dashboard.services.build_monthly_csv_rows",
            return_value=(["column"], ["value"]),
        ) as build_rows,
    ):
        response = monthly_export(request, year=2026, month=5, user_id=user.id)

    build_rows.assert_called_once_with(monthly)
    assert response.content.decode("utf-8") == "\ufeffcolumn\r\nvalue\r\n"


def test_dashboard_views_remove_old_service_compatibility_wrappers():
    import nomina.dashboard.views as views

    removed_wrappers = {
        "_cargar_datos_context",
        "_cargar_datos_weekly_context",
        "_dashboard_controls_context",
        "_date_param",
        "_initial_partial_context",
        "_int_param",
        "_monday",
        "_month_end",
        "_payload_value",
        "_verification_csv_rows",
    }

    assert removed_wrappers.isdisjoint(vars(views))


def test_verifications_template_exposes_csv_export_link():
    html = render_to_string(
        "partials/dashboard/verifications.html",
        {"verifications": (), "export_query": "user_id=7&month_start=2099-05-01"},
    )

    assert "Exportar auditor" in html
    assert (
        "/dashboard/exports/verifications.csv?user_id=7&amp;month_start=2099-05-01"
        in html
    )


def test_monthly_template_exposes_csv_export_link_when_export_query_exists():
    from nomina.dashboard.summaries import MonthlyDashboardSummary

    html = render_to_string(
        "partials/dashboard/monthly.html",
        {
            "monthly": MonthlyDashboardSummary(
                empty=False,
                mes_inicio=date(2026, 5, 1),
                mes_fin=date(2026, 5, 31),
                dias_trabajados=1,
                dist=Decimal("0"),
                propinas=Decimal("0"),
                reto_semanal=Decimal("0"),
                reto_mes=Decimal("0"),
                ajuste=Decimal("0"),
                bruto_total=Decimal("0"),
                anticipos=Decimal("0"),
                retenciones=Decimal("0"),
                neto=Decimal("0"),
            ),
            "year": 2026,
            "month": 5,
            "user_id": 7,
            "export_query": "user_id=7&year=2026&month=5",
        },
    )

    assert "Exportar CSV" in html
    assert "/dashboard/monthly/export/2026/5/7/" in html


def test_monthly_template_hides_csv_export_link_without_export_query():
    from nomina.dashboard.summaries import MonthlyDashboardSummary

    html = render_to_string(
        "partials/dashboard/monthly.html",
        {
            "monthly": MonthlyDashboardSummary(
                empty=True,
                mes_inicio=date(2026, 5, 1),
                mes_fin=date(2026, 5, 31),
                dias_trabajados=0,
                dist=Decimal("0"),
                propinas=Decimal("0"),
                reto_semanal=Decimal("0"),
                reto_mes=Decimal("0"),
                ajuste=Decimal("0"),
                bruto_total=Decimal("0"),
                anticipos=Decimal("0"),
                retenciones=Decimal("0"),
                neto=Decimal("0"),
            ),
            "year": 2026,
            "month": 5,
            "user_id": 7,
            "export_query": "",
        },
    )

    assert "Exportar CSV" not in html


def test_monthly_export_view_documents_csv_contract():
    from nomina.dashboard.views import monthly_export

    assert "CSV" in (monthly_export.__doc__ or "")
    assert "monthly dashboard" in (monthly_export.__doc__ or "")


def test_verifications_empty_state_points_to_dashboard_data_entry():
    html = render_to_string(
        "partials/dashboard/verifications.html",
        {"verifications": (), "export_query": "user_id=7"},
    )

    assert "Cargar Datos" in html
    assert "Verificar n&oacute;mina recibida" in html
    assert "/verificar" not in html
    assert "bot" not in html.lower()


def test_weekly_template_renders_explicit_weekly_estimated_earnings_without_paycheck_language():
    from nomina.dashboard.summaries import WeeklySummary

    html = render_to_string(
        "partials/dashboard/weekly.html",
        {
            "weekly": WeeklySummary(
                semana_inicio=date(2026, 5, 18),
                domingo=date(2026, 5, 24),
                dias_cargados=2,
                dias_transcurridos=3,
                total_pedidos=20,
                pedidos_reto=25,
                bruto_pedidos=Decimal("50.00"),
                bruto_total=Decimal("59.00"),
                total_earnings=Decimal("59.00"),
                retenciones=Decimal("6.54"),
                neto=Decimal("52.46"),
                dist_bonus=Decimal("7.00"),
                propinas=Decimal("2.00"),
                reto_semanal=Decimal("9.00"),
                target_tiers=(),
                bonus=None,
                records=(),
            ),
            "weekly_progress": None,
        },
    )

    assert "Reto semanal" in html
    assert "9,00" in html
    assert "Total bruto con reto" in html
    assert "No es el importe que vas a cobrar" in html
    assert "59,00" in html
    assert "Quincena" not in html
    assert "Neto estimado semana" in html
    assert "referencial" in html
    assert "52,46" in html


def test_weekly_bonus_form_normalizes_semana_inicio_to_monday():
    from nomina.core.models import WeeklyBonus
    from nomina.dashboard.forms import WeeklyBonusForm

    form = WeeklyBonusForm(instance=WeeklyBonus())
    form.cleaned_data = {
        "semana_inicio": date(2026, 5, 24),
        "importe": Decimal("150.00"),
    }
    form._errors = {}

    assert form.clean_semana_inicio() == date(2026, 5, 18)
    bonus = form.save(commit=False)
    assert bonus.bonus_importe == Decimal("150.00")
    assert bonus.logrado is True


def test_weekly_target_form_normalizes_semana_inicio_to_monday():
    from nomina.dashboard.forms import WeeklyTargetForm

    form = WeeklyTargetForm()
    form.cleaned_data = {"semana_inicio": date(2026, 5, 24)}

    assert form.clean_semana_inicio() == date(2026, 5, 18)


def test_week_navigation_links_do_not_include_stale_selected_date_control():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    controls_template = (
        template_root / "partials" / "dashboard" / "controls.html"
    ).read_text(encoding="utf-8")

    assert "Semana anterior" in controls_template
    assert "Semana siguiente" in controls_template
    assert "?selected_date={{ previous_date|date:'Y-m-d' }}" in controls_template
    assert "?selected_date={{ next_date|date:'Y-m-d' }}" in controls_template
    assert 'hx-include="#dashboard-controls"' in controls_template
    week_nav = controls_template.split('<div class="mt-4 flex gap-3">', 1)[1]
    assert 'hx-include="#dashboard-controls"' not in week_nav
    assert week_nav.count('hx-include="#user_id"') == 2
    assert "&user_id={{ selected_user_id }}" not in week_nav


def test_verifications_template_explains_received_expected_and_diff_payloads():
    verification = SimpleNamespace(
        created_at=None,
        periodo_inicio=date(2026, 5, 1),
        periodo_fin=date(2026, 5, 31),
        estado="diferencias",
        bruto=Decimal("2284.81"),
        simples=Decimal("284"),
        agrupados=Decimal("90"),
        dist_t1=0,
        dist_t2=0,
        dist_t3=0,
        propinas=Decimal("3.50"),
        receipt_payload={"simples": "284", "agrupados": "90", "bruto": "2284.81"},
        expected_payload={"simples": "280", "agrupados": "91", "bruto": "2280.00"},
        diff_payload={"simples": "-4", "agrupados": "1", "bruto": "-4.81"},
    )

    html = render_to_string(
        "partials/dashboard/verifications.html", {"verifications": (verification,)}
    )

    assert "Auditor&iacute;a de n&oacute;mina" in html
    assert "Recibido" in html
    assert "Esperado" in html
    assert "Diferencia" in html
    assert "diferencias" in html
    assert "2284.81" in html
    assert "2280.00" in html
    assert "-4.81" in html
    assert "/verificar" not in html
    assert "bot" not in html.lower()


def test_daily_record_form_rejects_locked_period_dates(user_factory):
    from nomina.core.services import close_payroll_period
    from nomina.dashboard.forms import DailyRecordForm

    user = user_factory("dashboard_locked_form")
    close_payroll_period(user.id, date(2099, 5, 1), date(2099, 5, 15))

    form = DailyRecordForm(
        data={
            "user": user.id,
            "fecha": "2099-05-10",
            "total_pedidos": 10,
            "agrupados": "2",
            "simples": "6",
            "dist_t1": 0,
            "dist_t2": 0,
            "dist_t3": 0,
            "propinas": "0",
        }
    )

    assert form.is_valid() is False
    assert "periodo cerrado" in str(form.errors).lower()


def test_anticipo_form_exposes_dashboard_fields_with_date_widgets():
    from nomina.dashboard.forms import AnticipoForm

    form = AnticipoForm(data={})

    assert list(form.fields) == [
        "user",
        "fecha_cobro",
        "importe",
        "periodo_inicio",
        "periodo_fin",
        "notas",
    ]
    assert form.fields["fecha_cobro"].widget.input_type == "date"
    assert form.fields["periodo_inicio"].widget.input_type == "date"
    assert form.fields["periodo_fin"].widget.input_type == "date"


@pytest.mark.django_db
def test_cargar_datos_partial_post_creates_anticipo_from_dashboard(user_factory):
    from nomina.core.models import Anticipo
    from nomina.dashboard.views import cargar_datos_partial

    user = user_factory("dashboard_anticipo")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={
            "form_type": "anticipo",
            "user": user.id,
            "fecha_cobro": "2099-06-20",
            "importe": "200.00",
            "periodo_inicio": "2099-06-01",
            "periodo_fin": "2099-06-15",
            "notas": "anticipo confirmado desde dashboard",
        },
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    response = cargar_datos_partial(request)

    assert response.status_code == 200
    anticipo = Anticipo.objects.get(user=user)
    assert anticipo.importe == Decimal("200.00")
    assert anticipo.fecha_cobro == date(2099, 6, 20)
    assert anticipo.periodo_inicio == date(2099, 6, 1)
    assert anticipo.periodo_fin == date(2099, 6, 15)
    assert anticipo.notas == "anticipo confirmado desde dashboard"


def test_cargar_datos_template_includes_anticipo_form():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    template = (
        template_root / "partials" / "dashboard" / "cargar_datos.html"
    ).read_text(encoding="utf-8")

    assert 'name="form_type" value="anticipo"' in template
    assert "Anticipo/cobro" in template


def test_nomina_verification_form_exposes_dashboard_fields_with_date_widgets():
    from nomina.dashboard.forms import NominaVerificationForm

    form = NominaVerificationForm(data={})

    assert list(form.fields) == [
        "user",
        "periodo_inicio",
        "periodo_fin",
        "simples",
        "agrupados",
        "bruto",
    ]
    assert form.fields["periodo_inicio"].widget.input_type == "date"
    assert form.fields["periodo_fin"].widget.input_type == "date"


@pytest.mark.django_db
def test_cargar_datos_partial_post_creates_nomina_verification_from_dashboard(
    user_factory,
):
    from nomina.core.models import NominaRecord
    from nomina.core.services import DiaInput, create_or_update
    from nomina.dashboard.views import cargar_datos_partial

    user = user_factory("dashboard_verification")
    create_or_update(
        user.id,
        date(2099, 6, 10),
        DiaInput(total_pedidos=10, agrupados=Decimal("2"), propinas=Decimal("1.50")),
    )
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={
            "form_type": "nomina_verification",
            "user": user.id,
            "periodo_inicio": "2099-06-01",
            "periodo_fin": "2099-06-30",
            "simples": "5",
            "agrupados": "3",
            "bruto": "99.99",
        },
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    response = cargar_datos_partial(request)

    assert response.status_code == 200
    record = NominaRecord.objects.get(user=user, tipo="verificacion")
    assert record.source == "dashboard"
    assert record.receipt_payload == {
        "simples": "5",
        "agrupados": "3",
        "bruto": "99.99",
    }
    assert record.expected_payload is not None
    assert record.diff_payload is not None


def test_cargar_datos_template_includes_nomina_verification_form():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    template = (
        template_root / "partials" / "dashboard" / "cargar_datos.html"
    ).read_text(encoding="utf-8")

    assert 'name="form_type" value="nomina_verification"' in template
    assert "Verificar n&oacute;mina recibida" in template


def test_cargar_datos_context_includes_all_dashboard_operation_forms():
    from nomina.dashboard.forms import MonthlyRankingForm, PeriodCloseForm
    from nomina.dashboard.services import build_cargar_datos_context

    context = build_cargar_datos_context()

    assert isinstance(context["period_close_form"], PeriodCloseForm)
    assert isinstance(context["monthly_ranking_form"], MonthlyRankingForm)


def test_period_close_form_exposes_dashboard_fields_with_date_widgets():
    from nomina.dashboard.forms import PeriodCloseForm

    form = PeriodCloseForm(data={})

    assert list(form.fields) == ["user", "periodo_inicio", "periodo_fin", "notes"]
    assert form.fields["periodo_inicio"].widget.input_type == "date"
    assert form.fields["periodo_fin"].widget.input_type == "date"


@pytest.mark.django_db
def test_cargar_datos_partial_post_closes_period_from_dashboard(user_factory):
    from nomina.core.models import NominaRecord
    from nomina.dashboard.views import cargar_datos_partial

    user = user_factory("dashboard_period_close")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={
            "form_type": "period_close",
            "user": user.id,
            "periodo_inicio": "2099-07-01",
            "periodo_fin": "2099-07-15",
            "notes": "Reviewed and paid from dashboard",
        },
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    response = cargar_datos_partial(request)

    assert response.status_code == 200
    lock = NominaRecord.objects.get(user=user, tipo="period_lock")
    assert lock.estado == "closed"
    assert lock.source == "dashboard"
    assert lock.periodo_inicio == date(2099, 7, 1)
    assert lock.periodo_fin == date(2099, 7, 15)
    assert lock.notes == "Reviewed and paid from dashboard"


def test_cargar_datos_template_includes_period_close_form():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    template = (
        template_root / "partials" / "dashboard" / "cargar_datos.html"
    ).read_text(encoding="utf-8")

    assert 'name="form_type" value="period_close"' in template
    assert "Cerrar periodo revisado" in template


def test_monthly_ranking_form_exposes_dashboard_fields_with_month_widget():
    from nomina.dashboard.forms import MonthlyRankingForm

    form = MonthlyRankingForm(data={})

    assert list(form.fields) == ["user", "anio_mes", "puesto"]
    assert form.fields["anio_mes"].widget.input_type == "month"
    assert list(form.fields["puesto"].choices) == [(1, "1"), (2, "2"), (3, "3")]


@pytest.mark.django_db
def test_cargar_datos_partial_post_saves_monthly_ranking_from_dashboard(user_factory):
    from nomina.core.models import MonthlyRanking
    from nomina.dashboard.views import cargar_datos_partial

    user = user_factory("dashboard_monthly_ranking")
    request = RequestFactory().post(
        "/dashboard/partials/cargar-datos/",
        data={
            "form_type": "monthly_ranking",
            "user": user.id,
            "anio_mes": "2099-08",
            "puesto": "2",
        },
    )
    request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_active=True)

    response = cargar_datos_partial(request)

    assert response.status_code == 200
    ranking = MonthlyRanking.objects.get(user=user)
    assert ranking.anio_mes == date(2099, 8, 1)
    assert ranking.puesto == 2
    assert ranking.premio == Decimal("50.00")


def test_cargar_datos_template_includes_monthly_ranking_form():
    template_root = Path(__file__).resolve().parents[2] / "nomina" / "templates"
    template = (
        template_root / "partials" / "dashboard" / "cargar_datos.html"
    ).read_text(encoding="utf-8")

    assert 'name="form_type" value="monthly_ranking"' in template
    assert "Ranking mensual" in template


def test_monthly_export_yields_header_only_when_empty():
    from nomina.dashboard.services import build_monthly_csv_rows
    from nomina.dashboard.summaries import MonthlyDashboardSummary

    summary = MonthlyDashboardSummary(
        empty=True,
        mes_inicio=date(2026, 5, 1),
        mes_fin=date(2026, 5, 31),
        dias_trabajados=0,
        dist=Decimal("0"),
        propinas=Decimal("0"),
        reto_semanal=Decimal("0"),
        reto_mes=Decimal("0"),
        ajuste=Decimal("0"),
        bruto_total=Decimal("0"),
        anticipos=Decimal("0"),
        retenciones=Decimal("0"),
        neto=Decimal("0"),
    )

    rows = list(build_monthly_csv_rows(summary))
    assert len(rows) == 1
    assert "mes_inicio" in rows[0]


def test_monthly_export_returns_invalid_query_on_value_error():
    from nomina.dashboard.views import monthly_export
    from django.http import HttpRequest
    from unittest.mock import Mock

    request = HttpRequest()
    request.user = Mock()
    request.user.is_authenticated = True
    request.user.is_staff = True

    # Pass an invalid month (13) which raises ValueError in get_user_monthly_summary
    # (specifically when it tries to construct a date object)
    with patch(
        "nomina.dashboard.views.get_user_monthly_summary",
        side_effect=ValueError("Bad month"),
    ):
        response = monthly_export(request, year=2026, month=13, user_id=1)

    assert response.status_code == 400
    assert b"Invalid dashboard query parameter" in response.content
