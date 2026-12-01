"""Dashboard state must survive a reload, and toasts must be on screen."""

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import reverse

pytestmark = pytest.mark.django_db

DASHBOARD_DIR = Path(settings.BASE_DIR) / "nomina"


@pytest.fixture
def staff_client(client, user_factory):
    staff = user_factory("nav_state_staff")
    staff.is_staff = True
    staff.save()
    client.force_login(staff)
    return client


@pytest.mark.parametrize(
    ("partial", "section"),
    [
        ("dashboard-overview-partial", "overview"),
        ("dashboard-weekly-partial", "weekly"),
        ("dashboard-monthly-partial", "monthly"),
        ("dashboard-verifications-partial", "verifications"),
        ("dashboard-cargar-datos-partial", "cargar-datos"),
    ],
)
def test_htmx_partials_push_a_url_that_restores_section_user_and_date(
    staff_client, user_factory, partial, section
):
    rider = user_factory("nav_state_rider")

    response = staff_client.get(
        reverse(partial),
        {"user_id": rider.id, "selected_date": "2026-11-20"},
        HTTP_HX_REQUEST="true",
    )

    assert response.status_code == 200
    assert response["HX-Push-Url"] == (
        f"/dashboard/?section={section}&user_id={rider.id}&selected_date=2026-11-20"
    )


def test_pushed_url_reloads_the_same_rider_and_week(staff_client, user_factory):
    rider = user_factory("nav_state_reload")
    pushed = staff_client.get(
        reverse("dashboard-weekly-partial"),
        {"user_id": rider.id, "selected_date": "2026-11-20"},
        HTTP_HX_REQUEST="true",
    )["HX-Push-Url"]

    page = staff_client.get(pushed).content.decode()

    assert re.search(rf'<option value="{rider.id}"\s+selected>', page)
    assert "Semana 16/11 &ndash; 22/11/2026" in page


def test_full_page_requests_do_not_push_a_url(staff_client):
    response = staff_client.get(reverse("dashboard"))

    assert "HX-Push-Url" not in response


def test_every_toast_container_class_exists_in_the_dashboard_css():
    template = (
        DASHBOARD_DIR / "templates" / "pages" / "dashboard" / "base_dashboard.html"
    ).read_text(encoding="utf-8")
    css = (
        DASHBOARD_DIR / "dashboard" / "static" / "dashboard" / "dashboard.css"
    ).read_text(encoding="utf-8")
    classes = re.search(r'id="toast-container" class="([^"]+)"', template).group(1)

    # The CSS is hand-written, so a class missing here silently does nothing:
    # without bottom/right/z-index the toasts were rendered off-screen.
    missing = [
        name
        for name in classes.split()
        if not re.search(rf"\.{re.escape(name)}\s*[{{,:]", css)
    ]
    assert missing == []
