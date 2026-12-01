import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from nomina.core.models import TelegramProfile


@pytest.mark.django_db
def test_signup_creates_auth_user_profile_and_logs_in(client):
    response = client.post(
        reverse("signup"),
        data={
            "username": "new_driver",
            "password1": "StrongPass123!",
            "password2": "StrongPass123!",
        },
    )

    user = get_user_model().objects.get(username="new_driver")
    assert response.status_code == 302
    assert response["Location"] == reverse("dashboard")
    assert TelegramProfile.objects.filter(user=user).exists()
    assert int(client.session["_auth_user_id"]) == user.id


@pytest.mark.django_db
def test_signup_rejects_duplicate_username_without_profile_side_effect(client):
    existing = get_user_model().objects.create_user(
        username="existing", password="pass12345"
    )

    response = client.post(
        reverse("signup"),
        data={
            "username": "existing",
            "password1": "StrongPass123!",
            "password2": "StrongPass123!",
        },
    )

    assert response.status_code == 200
    assert get_user_model().objects.filter(username="existing").count() == 1
    assert not TelegramProfile.objects.filter(user=existing).exists()
