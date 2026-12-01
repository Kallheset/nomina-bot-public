import pytest
from django.test import Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from nomina.core.models import TelegramProfile


@pytest.mark.django_db
def test_anonymous_user_cannot_access_dashboard():
    client = Client()
    urls = [
        reverse("dashboard"),
        reverse("dashboard-overview-partial"),
        reverse("dashboard-weekly-partial"),
        reverse("dashboard-period-partial"),
        reverse("dashboard-monthly-partial"),
        reverse("dashboard-verifications-partial"),
        reverse("dashboard-verifications-export"),
        reverse("dashboard-cargar-datos-partial"),
    ]
    for url in urls:
        response = client.get(url)
        assert response.status_code == 302
        assert "/auth/login/" in response["Location"]


@pytest.mark.django_db
def test_anonymous_user_cannot_delete_daily_record():
    target = get_user_model().objects.create_user(username="delete_target")

    response = Client().post(
        reverse(
            "dashboard-delete-daily-record",
            kwargs={"user_id": target.id, "fecha": "2026-03-10"},
        )
    )

    assert response.status_code == 302
    assert "/auth/login/" in response["Location"]


@pytest.mark.django_db
def test_regular_user_cannot_delete_daily_record_for_any_user():
    get_user_model().objects.create_user(
        username="regular_delete_user", password="pass123"
    )
    target = get_user_model().objects.create_user(username="delete_target")
    client = Client()
    client.login(username="regular_delete_user", password="pass123")

    response = client.post(
        reverse(
            "dashboard-delete-daily-record",
            kwargs={"user_id": target.id, "fecha": "2026-03-10"},
        )
    )

    assert response.status_code == 403


@pytest.mark.django_db
def test_regular_user_restricted_to_own_driver_record():
    driver1 = get_user_model().objects.create_user(
        username="driver1", password="pass123"
    )
    driver2 = get_user_model().objects.create_user(username="driver2")
    TelegramProfile.objects.create(user=driver1, telegram_chat_id=111)
    TelegramProfile.objects.create(user=driver2, telegram_chat_id=222)

    client = Client()
    client.login(username="driver1", password="pass123")

    response = client.get(reverse("dashboard"))
    assert response.status_code == 200
    assert response.context["selected_user_id"] == driver1.id

    response = client.get(reverse("dashboard"), {"user_id": driver2.id})
    assert response.status_code == 403

    partials = [
        reverse("dashboard-overview-partial"),
        reverse("dashboard-weekly-partial"),
        reverse("dashboard-period-partial"),
        reverse("dashboard-monthly-partial"),
        reverse("dashboard-verifications-partial"),
        reverse("dashboard-verifications-export"),
    ]
    for partial_url in partials:
        response = client.get(partial_url, {"user_id": driver2.id})
        assert response.status_code == 403

    for partial_url in partials:
        response = client.get(
            partial_url, {"user_id": driver1.id, "selected_date": "2026-06-01"}
        )
        assert response.status_code != 403


@pytest.mark.django_db
def test_regular_user_cannot_access_cargar_datos():
    get_user_model().objects.create_user(username="driver1", password="pass123")
    client = Client()
    client.login(username="driver1", password="pass123")

    response = client.get(reverse("dashboard-cargar-datos-partial"))
    assert response.status_code == 403

    response = client.post(
        reverse("dashboard-cargar-datos-partial"), data={"form_type": "daily_record"}
    )
    assert response.status_code == 403


@pytest.mark.django_db
def test_staff_user_can_access_any_driver_record():
    driver1 = get_user_model().objects.create_user(username="driver1")
    driver2 = get_user_model().objects.create_user(username="driver2")
    TelegramProfile.objects.create(user=driver1, telegram_chat_id=111)
    TelegramProfile.objects.create(user=driver2, telegram_chat_id=222)

    get_user_model().objects.create_user(
        username="dashboard_admin", password="adminpass", is_staff=True
    )
    client = Client()
    client.login(username="dashboard_admin", password="adminpass")

    response = client.get(reverse("dashboard"), {"user_id": driver2.id})
    assert response.status_code == 200
    assert response.context["selected_user_id"] == driver2.id

    response = client.get(
        reverse("dashboard-overview-partial"),
        {"user_id": driver2.id, "selected_date": "2026-06-01"},
    )
    assert response.status_code != 403

    response = client.get(
        reverse("dashboard-cargar-datos-partial"),
        {"user_id": driver2.id, "selected_date": "2026-06-01"},
    )
    assert response.status_code != 403
