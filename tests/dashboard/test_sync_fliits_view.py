from unittest.mock import patch
from django.urls import reverse
import pytest

TASK_DELAY = "nomina.core.tasks.sync_fliits_daily_records_task.delay"


@pytest.mark.django_db
def test_sync_fliits_action_requires_login(client):
    url = reverse("dashboard-sync-fliits")
    response = client.post(url)
    assert response.status_code == 302
    assert "/auth/login/" in response["Location"]


@pytest.mark.django_db
def test_sync_fliits_action_denies_non_staff(client, user_factory):
    user = user_factory("regular_sync_user")
    user.is_staff = False
    user.is_superuser = False
    user.save()
    client.force_login(user)
    url = reverse("dashboard-sync-fliits")
    response = client.post(url)
    assert response.status_code == 403


@pytest.mark.django_db
def test_sync_fliits_action_queues_the_sync_task_for_staff(
    client, settings, user_factory
):
    staff_user = user_factory("staff_sync_user")
    staff_user.is_staff = True
    staff_user.save()
    target_user = user_factory("sync_target_user")
    settings.SYNC_USERNAME = target_user.username
    client.force_login(staff_user)
    url = reverse("dashboard-sync-fliits")

    # The sync talks to IMAP and can outlast the gunicorn timeout, so the view
    # must hand it to Celery instead of running it inside the request.
    with (
        patch(TASK_DELAY) as delay,
        patch("nomina.core.tasks.run_fliits_sync") as run_sync,
    ):
        response = client.post(
            url,
            {
                "user_id": target_user.id,
                "selected_date": "2026-07-30",
                "section": "weekly",
            },
            HTTP_HX_REQUEST="true",
        )

    assert response.status_code == 200
    delay.assert_called_once_with()
    run_sync.assert_not_called()
    assert "Sincronización iniciada" in response.content.decode()


@pytest.mark.django_db
def test_sync_fliits_action_reports_when_the_task_cannot_be_queued(
    client, settings, user_factory
):
    staff_user = user_factory("staff_sync_broker_down")
    staff_user.is_staff = True
    staff_user.save()
    target_user = user_factory("sync_target_broker_down")
    settings.SYNC_USERNAME = target_user.username
    client.force_login(staff_user)

    with patch(TASK_DELAY, side_effect=OSError("broker unreachable")):
        response = client.post(
            reverse("dashboard-sync-fliits"),
            {
                "user_id": target_user.id,
                "selected_date": "2026-07-30",
                "section": "weekly",
            },
            HTTP_HX_REQUEST="true",
        )

    assert response.status_code == 200
    body = response.content.decode()
    assert "No se pudo iniciar la sincronización" in body
    assert "broker unreachable" not in body


@pytest.mark.django_db
def test_sync_fliits_action_rejects_invalid_user_id(client, user_factory):
    user = user_factory("staff_sync_invalid_user")
    user.is_staff = True
    user.save()
    client.force_login(user)

    with patch(TASK_DELAY) as delay:
        response = client.post(
            reverse("dashboard-sync-fliits"), {"user_id": "not-an-id"}
        )

    assert response.status_code == 400
    delay.assert_not_called()


@pytest.mark.django_db
def test_sync_fliits_action_refuses_drivers_other_than_the_mailbox_owner(
    client, settings, user_factory
):
    staff_user = user_factory("staff_sync_other")
    staff_user.is_staff = True
    staff_user.save()
    other_driver = user_factory("other_driver")
    settings.SYNC_USERNAME = "mailbox_owner"
    client.force_login(staff_user)

    with patch(TASK_DELAY) as delay:
        response = client.post(
            reverse("dashboard-sync-fliits"),
            {
                "user_id": other_driver.id,
                "selected_date": "2026-07-30",
                "section": "weekly",
            },
            HTTP_HX_REQUEST="true",
        )

    assert response.status_code == 200
    delay.assert_not_called()
    assert "solo sincroniza a mailbox_owner" in response.content.decode()
