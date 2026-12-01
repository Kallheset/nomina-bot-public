from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from nomina.core.tasks import build_fliits_sync_service, sync_fliits_daily_records_task
from nomina.core.services.sync import SyncSummary


@pytest.mark.django_db
def test_scheduled_sync_requires_an_explicit_configured_target(settings, user_factory):
    user_factory("available_but_not_configured")
    settings.SYNC_USERNAME = ""

    with pytest.raises(RuntimeError, match="SYNC_USERNAME must configure"):
        build_fliits_sync_service()


@pytest.mark.django_db
def test_sync_rejects_missing_explicit_or_configured_targets(settings, user_factory):
    fallback_user = user_factory("must_not_receive_sync")
    settings.SYNC_USERNAME = "missing_user"

    with pytest.raises(
        RuntimeError, match="Configured FLiiTS sync user is unavailable"
    ):
        build_fliits_sync_service()
    with pytest.raises(RuntimeError, match="Requested FLiiTS sync user is unavailable"):
        build_fliits_sync_service(user_id=fallback_user.id + 999_999)


@pytest.mark.django_db
def test_scheduled_sync_uses_the_configured_target(settings, user_factory):
    target_user = user_factory("configured_sync_target")
    settings.SYNC_USERNAME = target_user.username

    service = build_fliits_sync_service()

    assert service.user_id == target_user.id


def test_sync_task_runs_default_range_and_notifies_completed_summary():
    summary = SyncSummary(
        updated_dates=[date(2026, 3, 10)],
        skipped_locked_dates=[date(2026, 3, 9)],
        updated_target_weeks=[date(2026, 3, 2)],
        skipped_locked_target_weeks=[date(2026, 2, 23)],
        dry_run_target_weeks=[date(2026, 3, 9)],
    )

    with (
        patch("nomina.core.tasks.run_fliits_sync", return_value=summary) as run_sync,
        patch(
            "nomina.core.tasks.fliits_sync_completed.send_robust",
            return_value=[(object(), RuntimeError("telegram unavailable"))],
        ) as notify,
    ):
        result = sync_fliits_daily_records_task.run()

    run_sync.assert_called_once_with(days=14, dry_run=False)
    notify.assert_called_once_with(
        sender=sync_fliits_daily_records_task, summary=summary
    )
    assert result == {
        "updated": 1,
        "skipped": 1,
        "dry_run": 0,
        "updated_target_weeks": 1,
        "skipped_locked_target_weeks": 1,
        "dry_run_target_weeks": 1,
    }


def test_sync_task_notifies_failure_once_after_exhausting_retries():
    error = RuntimeError("imap unavailable")

    with (
        patch("nomina.core.tasks.run_fliits_sync", side_effect=error) as run_sync,
        patch("nomina.core.tasks.fliits_sync_failed.send_robust") as notify_error,
    ):
        result = sync_fliits_daily_records_task.apply()

    assert result.failed()
    assert result.result is error
    assert run_sync.call_count == 1 + sync_fliits_daily_records_task.max_retries
    notify_error.assert_called_once_with(
        sender=sync_fliits_daily_records_task, error=error
    )


def test_sync_task_retry_that_succeeds_sends_no_failure_notice():
    summary = SyncSummary(updated_dates=[date(2026, 3, 10)])

    with (
        patch(
            "nomina.core.tasks.run_fliits_sync",
            side_effect=[RuntimeError("imap unavailable"), summary],
        ) as run_sync,
        patch("nomina.core.tasks.fliits_sync_failed.send_robust") as notify_error,
        patch("nomina.core.tasks.fliits_sync_completed.send_robust") as notify_done,
    ):
        result = sync_fliits_daily_records_task.apply()

    assert result.successful()
    assert result.result["updated"] == 1
    assert run_sync.call_count == 2
    notify_error.assert_not_called()
    notify_done.assert_called_once_with(
        sender=sync_fliits_daily_records_task, summary=summary
    )


def test_sync_task_is_registered_for_1735_daily_beat_schedule():
    from nomina.config.celery import app

    schedule_entry = app.conf.beat_schedule["sync-fliits-daily-1735"]

    assert schedule_entry["task"] == "nomina.core.sync_fliits_daily_records"
    assert str(schedule_entry["schedule"]) == "<crontab: 35 17 * * * (m/h/dM/MY/d)>"


def test_sync_task_has_bounded_retry_backoff_and_execution_limits():
    task = sync_fliits_daily_records_task

    assert task.autoretry_for == (Exception,)
    assert task.retry_backoff is True
    assert task.retry_backoff_max == 300
    assert task.retry_jitter is True
    assert task.max_retries == 3
    assert task.soft_time_limit == 120
    assert task.time_limit == 150


def test_sync_messages_render_summary_and_safe_error_detail():
    from nomina.bot.messages import format_fliits_sync_error, format_fliits_sync_summary

    summary = SyncSummary(
        updated_dates=[date(2026, 3, 10), date(2026, 3, 11)],
        skipped_locked_dates=[date(2026, 3, 9)],
    )

    assert format_fliits_sync_summary(summary) == "Sync complete: 2 updated, 1 skipped"
    assert format_fliits_sync_error(RuntimeError("password=secret")) == (
        "Sync failed: RuntimeError"
    )


def test_sync_message_reports_target_only_activity():
    from nomina.bot.messages import format_fliits_sync_summary

    summary = SyncSummary(
        updated_target_weeks=[date(2026, 3, 2)],
        skipped_locked_target_weeks=[date(2026, 2, 23)],
        dry_run_target_weeks=[date(2026, 3, 9)],
    )

    assert format_fliits_sync_summary(summary) == (
        "Sync complete: 0 updated, 0 skipped; targets: 1 updated, 1 skipped, 1 dry-run"
    )


def test_notification_dispatcher_sends_summary_to_linked_administrators():
    from nomina.bot.services import notify_fliits_sync

    profile = SimpleNamespace(telegram_chat_id=456)
    sent = []

    async def send_message(**kwargs):
        sent.append(kwargs)

    application = SimpleNamespace(bot=SimpleNamespace(send_message=send_message))
    summary = SyncSummary(updated_dates=[date(2026, 3, 10)])

    with (
        patch("nomina.bot.services._linked_admin_profiles", return_value=[profile]),
        patch("nomina.bot.services.build_application", return_value=application),
    ):
        delivered = notify_fliits_sync(summary)

    assert delivered == 1
    assert sent == [
        {
            "chat_id": 456,
            "text": "Sync complete: 1 updated, 0 skipped",
            "parse_mode": "Markdown",
        }
    ]


def test_notification_failure_does_not_prevent_the_next_administrator():
    from nomina.bot.services import notify_fliits_sync

    profiles = [
        SimpleNamespace(telegram_chat_id=111),
        SimpleNamespace(telegram_chat_id=222),
    ]
    summary = SyncSummary(updated_target_weeks=[date(2026, 3, 2)])

    with (
        patch("nomina.bot.services._linked_admin_profiles", return_value=profiles),
        patch(
            "nomina.bot.services._send_message",
            side_effect=[RuntimeError("telegram token=secret"), None],
        ) as send_message,
        patch("nomina.bot.services.logger.warning") as warning,
    ):
        delivered = notify_fliits_sync(summary)

    assert delivered == 1
    assert send_message.call_count == 2
    assert send_message.call_args_list[1].args[0] == 222
    warning.assert_called_once_with(
        "FLiiTS notification failed for one administrator",
        extra={"error_type": "RuntimeError"},
    )


def test_beat_schedules_run_on_spain_time():
    from nomina.config.celery import app

    # 17:35 sync and Monday 10:00 reports follow the rider's clock in Spain,
    # including the summer time change.
    assert str(app.timezone) == "Europe/Madrid"
