from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from celery.exceptions import Retry
from django.utils import timezone
from telegram.error import RetryAfter

from nomina.core.services import DiaInput, create_or_update, save_weekly_target


def profile_chat_id(user):
    return user.telegram_profile.telegram_chat_id


@pytest.mark.django_db
def test_build_weekly_report_payload_aggregates_weekly_metrics(user_factory):
    from nomina.core.services import build_weekly_report_payload

    user = user_factory("weekly_report")
    week_start = date(2099, 1, 5)
    create_or_update(
        user.id,
        week_start,
        DiaInput(total_pedidos=20, agrupados=Decimal("4"), propinas=Decimal("3.50")),
    )
    create_or_update(
        user.id,
        date(2099, 1, 7),
        DiaInput(
            total_pedidos=30,
            agrupados=Decimal("5"),
            propinas=Decimal("6.50"),
            dist_t1=3,
            dist_t2=2,
            dist_t3=1,
        ),
    )
    save_weekly_target(
        user.id,
        week_start,
        tier1_pedidos=40,
        tier2_pedidos=60,
        tier3_pedidos=80,
        tier1_premio=Decimal("25.00"),
        tier2_premio=Decimal("50.00"),
        tier3_premio=Decimal("75.00"),
    )

    payload = build_weekly_report_payload(user.id, week_start)

    assert payload.user_id == user.id
    assert payload.semana_inicio == week_start
    assert payload.semana_fin == date(2099, 1, 11)
    assert payload.dias_cargados == 2
    assert payload.total_pedidos == 50
    assert payload.pedidos_reto == 57
    assert payload.dist_bonus == Decimal("10.00")
    assert payload.propinas == Decimal("10.00")
    assert payload.reto_semanal_objetivo == 60
    assert payload.reto_semanal_porcentaje == Decimal("95.00")
    assert payload.reto_semanal_premio == Decimal("50.00")
    assert payload.reto_semanal_logrado is False


@pytest.mark.django_db
def test_build_weekly_report_payload_handles_empty_week(user_factory):
    from nomina.core.services import build_weekly_report_payload

    user = user_factory("empty_weekly_report")

    payload = build_weekly_report_payload(user.id, date(2099, 2, 2))

    assert payload.total_pedidos == 0
    assert payload.pedidos_reto == 0
    assert payload.dist_bonus == Decimal("0.00")
    assert payload.propinas == Decimal("0.00")
    assert payload.reto_semanal_objetivo is None
    assert payload.reto_semanal_porcentaje == Decimal("0.00")


def test_format_weekly_report_message_renders_payload_summary():
    from nomina.bot.messages import format_weekly_report_message
    from nomina.core.services import WeeklyReportPayload

    payload = WeeklyReportPayload(
        user_id=123,
        semana_inicio=date(2099, 1, 5),
        semana_fin=date(2099, 1, 11),
        dias_cargados=2,
        total_pedidos=50,
        pedidos_reto=59,
        dist_bonus=Decimal("10.00"),
        propinas=Decimal("10.00"),
        reto_semanal_objetivo=60,
        reto_semanal_porcentaje=Decimal("98.33"),
        reto_semanal_premio=Decimal("50.00"),
        reto_semanal_logrado=False,
    )

    message = format_weekly_report_message(payload)

    assert "📊 *Resumen semanal*" in message
    assert "05/01 – 11/01/2099" in message
    assert "Pedidos registrados : 50" in message
    assert "Pedidos para reto   : 59" in message
    assert "Reto semanal        : 59/60 (98,33%)" in message
    assert "Distancia           : 10,00 €" in message
    assert "Propinas            : 10,00 €" in message


@pytest.mark.django_db
def test_dispatch_weekly_report_sends_once_and_logs_success(user_factory):
    from nomina.bot.tasks import dispatch_weekly_report
    from nomina.core.models import ReportDispatchLog

    user = user_factory("dispatch_report", telegram_id=555001)
    create_or_update(
        user.id,
        date(2099, 1, 5),
        DiaInput(total_pedidos=12, agrupados=Decimal("0"), propinas=Decimal("2.00")),
    )
    sent_messages = []

    async def fake_send_message(chat_id, text, parse_mode=None):
        sent_messages.append((chat_id, text, parse_mode))

    fake_application = SimpleNamespace(
        bot=SimpleNamespace(send_message=fake_send_message)
    )

    with patch("nomina.bot.tasks.build_application", return_value=fake_application):
        first = dispatch_weekly_report.run(user.id, "2099-01-05")
        second = dispatch_weekly_report.run(user.id, "2099-01-05")

    assert first == {"user_id": user.id, "status": "sent"}
    assert second == {"user_id": user.id, "status": "skipped"}
    assert len(sent_messages) == 1
    assert sent_messages[0][0] == profile_chat_id(user)
    dispatch_log = ReportDispatchLog.objects.get(
        user=user,
        period_start=date(2099, 1, 5),
        report_type=ReportDispatchLog.ReportType.WEEKLY,
    )
    assert dispatch_log.status == ReportDispatchLog.Status.SENT
    assert dispatch_log.sent_at is not None
    assert dispatch_log.failure_reason is None
    assert dispatch_log.failed_at is None


@pytest.mark.django_db
def test_dispatch_weekly_report_updates_failed_log_on_manual_retry(user_factory):
    from nomina.bot.tasks import dispatch_weekly_report
    from nomina.core.models import ReportDispatchLog

    user = user_factory("manual_retry_report", telegram_id=555005)
    create_or_update(
        user.id,
        date(2099, 1, 5),
        DiaInput(total_pedidos=12, agrupados=Decimal("0"), propinas=Decimal("2.00")),
    )
    dispatch_log = ReportDispatchLog.objects.create(
        user=user,
        period_start=date(2099, 1, 5),
        report_type=ReportDispatchLog.ReportType.WEEKLY,
        status=ReportDispatchLog.Status.FAILED,
        failure_reason="previous failure",
        failed_at=timezone.now(),
    )
    sent_messages = []

    async def fake_send_message(chat_id, text, parse_mode=None):
        sent_messages.append((chat_id, text, parse_mode))

    fake_application = SimpleNamespace(
        bot=SimpleNamespace(send_message=fake_send_message)
    )

    with patch("nomina.bot.tasks.build_application", return_value=fake_application):
        result = dispatch_weekly_report.run(user.id, "2099-01-05")

    assert result == {"user_id": user.id, "status": "sent"}
    assert len(sent_messages) == 1
    dispatch_log.refresh_from_db()
    assert dispatch_log.status == ReportDispatchLog.Status.SENT
    assert dispatch_log.sent_at is not None
    assert dispatch_log.failure_reason is None
    assert dispatch_log.failed_at is None
    assert ReportDispatchLog.objects.filter(user=user).count() == 1


@pytest.mark.django_db
def test_dispatch_weekly_report_retries_with_telegram_retry_after(user_factory):
    from nomina.bot.tasks import dispatch_weekly_report

    user = user_factory("retry_report", telegram_id=555002)
    create_or_update(
        user.id,
        date(2099, 1, 5),
        DiaInput(total_pedidos=12, agrupados=Decimal("0"), propinas=Decimal("2.00")),
    )

    async def fail_with_retry_after(chat_id, text):
        raise RetryAfter(7)

    with (
        patch(
            "nomina.bot.tasks._send_weekly_report_message",
            side_effect=fail_with_retry_after,
        ),
        patch.object(dispatch_weekly_report, "retry", side_effect=Retry()) as retry,
    ):
        with pytest.raises(Retry):
            dispatch_weekly_report.run(user.id, "2099-01-05")

    retry.assert_called_once()
    assert retry.call_args.kwargs["countdown"] == 7
    assert isinstance(retry.call_args.kwargs["exc"], RetryAfter)


def test_dispatch_weekly_report_uses_manual_retry_without_dead_autoretry_config():
    from nomina.bot.tasks import dispatch_weekly_report

    assert getattr(dispatch_weekly_report, "autoretry_for", ()) == ()
    assert dispatch_weekly_report.max_retries == 3


@pytest.mark.django_db
def test_mark_weekly_report_failed_upserts_dead_letter_state(user_factory):
    from nomina.bot.tasks import _mark_weekly_report_failed
    from nomina.core.models import ReportDispatchLog

    user = user_factory("failed_report", telegram_id=555003)

    _mark_weekly_report_failed(
        user.id,
        "2099-01-05",
        RetryAfter(7),
    )

    dispatch_log = ReportDispatchLog.objects.get(
        user=user,
        period_start=date(2099, 1, 5),
        report_type=ReportDispatchLog.ReportType.WEEKLY,
    )
    assert dispatch_log.status == ReportDispatchLog.Status.FAILED
    assert "RetryAfter" in dispatch_log.failure_reason
    assert "7" in dispatch_log.failure_reason
    assert dispatch_log.failed_at is not None
    assert dispatch_log.sent_at is None


@pytest.mark.django_db
def test_dispatch_weekly_report_on_failure_records_failed_status(user_factory):
    from nomina.bot.tasks import dispatch_weekly_report
    from nomina.core.models import ReportDispatchLog

    user = user_factory("hook_failed_report", telegram_id=555004)

    dispatch_weekly_report.on_failure(
        RetryAfter(7),
        "task-id",
        args=[user.id, "2099-01-05"],
        kwargs={},
        einfo=None,
    )

    dispatch_log = ReportDispatchLog.objects.get(
        user=user,
        period_start=date(2099, 1, 5),
        report_type=ReportDispatchLog.ReportType.WEEKLY,
    )
    assert dispatch_log.status == ReportDispatchLog.Status.FAILED
    assert "RetryAfter" in dispatch_log.failure_reason
    assert dispatch_log.failed_at is not None
    assert dispatch_log.sent_at is None


@pytest.mark.django_db
def test_schedule_weekly_reports_staggers_dispatch_tasks(user_factory):
    from nomina.bot.tasks import schedule_weekly_reports

    users = [user_factory("first"), user_factory("second"), user_factory("third")]
    week_start = date(2099, 1, 5)
    queued = []

    def fake_apply_async(*, args, countdown):
        queued.append((args, countdown))

    with (
        patch("nomina.bot.tasks.build_weekly_report_payload") as build_payload,
        patch(
            "nomina.bot.tasks.dispatch_weekly_report.apply_async",
            side_effect=fake_apply_async,
        ),
    ):
        result = schedule_weekly_reports.run(week_start.isoformat())

    assert result == {"week_start": "2099-01-05", "queued": 3}
    assert [item[0] for item in queued] == [[user.id, "2099-01-05"] for user in users]
    assert [item[1] for item in queued] == [0.0, 0.1, 0.2]
    build_payload.assert_not_called()


@pytest.mark.django_db
def test_schedule_weekly_reports_skips_unlinked_profiles(user_factory):
    from nomina.bot.tasks import schedule_weekly_reports
    from nomina.core.models import TelegramProfile

    linked = user_factory("linked_weekly_report", telegram_id=556001)
    unlinked = user_factory("unlinked_weekly_report", telegram_id=556002)
    TelegramProfile.objects.filter(user=unlinked).update(telegram_chat_id=None)
    week_start = date(2099, 1, 5)
    queued = []

    with (
        patch("nomina.bot.tasks.build_weekly_report_payload") as build_payload,
        patch(
            "nomina.bot.tasks.dispatch_weekly_report.apply_async",
            side_effect=lambda *, args, countdown: queued.append((args, countdown)),
        ),
    ):
        result = schedule_weekly_reports.run(week_start.isoformat())

    queued_user_ids = [item[0][0] for item in queued]
    assert result["week_start"] == "2099-01-05"
    assert result["queued"] == len(queued_user_ids)
    assert linked.id in queued_user_ids
    assert unlinked.id not in queued_user_ids
    assert queued == [([linked.id, "2099-01-05"], 0.0)]
    build_payload.assert_not_called()


def test_linked_weekly_report_profiles_streams_queryset_in_chunks():
    from nomina.bot.tasks import (
        WEEKLY_REPORT_QUEUE_CHUNK_SIZE,
        _linked_weekly_report_profiles,
    )

    queryset = Mock()
    ordered = Mock()
    queryset.filter.return_value.order_by.return_value = ordered

    with patch(
        "nomina.bot.tasks.TelegramProfile.objects.select_related"
    ) as select_related:
        select_related.return_value = queryset
        result = _linked_weekly_report_profiles()

    select_related.assert_called_once_with("user")
    queryset.filter.assert_called_once_with(telegram_chat_id__isnull=False)
    queryset.filter.return_value.order_by.assert_called_once_with("user_id")
    ordered.iterator.assert_called_once_with(chunk_size=WEEKLY_REPORT_QUEUE_CHUNK_SIZE)
    assert result is ordered.iterator.return_value


@pytest.mark.django_db
def test_dispatch_weekly_report_skips_unlinked_user(user_factory):
    from nomina.bot.tasks import dispatch_weekly_report
    from nomina.core.models import TelegramProfile

    user = user_factory("dispatch_unlinked", telegram_id=556003)
    TelegramProfile.objects.filter(user=user).update(telegram_chat_id=None)

    with patch("nomina.bot.tasks._send_weekly_report_message") as send_message:
        result = dispatch_weekly_report.run(user.id, "2099-01-05")

    assert result == {"user_id": user.id, "status": "skipped_unlinked"}
    send_message.assert_not_called()


@pytest.mark.django_db
def test_dispatch_weekly_report_skips_existing_sent_before_building_payload(
    user_factory,
):
    from nomina.bot.tasks import dispatch_weekly_report
    from nomina.core.models import ReportDispatchLog

    user = user_factory("duplicate_report", telegram_id=556004)
    ReportDispatchLog.objects.create(
        user=user,
        period_start=date(2099, 1, 5),
        report_type=ReportDispatchLog.ReportType.WEEKLY,
        status=ReportDispatchLog.Status.SENT,
        sent_at=timezone.now(),
    )

    with patch("nomina.bot.tasks.build_weekly_report_payload") as build_payload:
        result = dispatch_weekly_report.run(user.id, "2099-01-05")

    assert result == {"user_id": user.id, "status": "skipped"}
    build_payload.assert_not_called()


def test_celery_beat_schedules_weekly_reports_on_monday_morning():
    from nomina.config.celery import app

    schedule_entry = app.conf.beat_schedule["weekly-reports-monday-1000"]

    assert schedule_entry["task"] == "nomina.bot.schedule_weekly_reports"
    assert str(schedule_entry["schedule"]) == "<crontab: 0 10 * * monday (m/h/dM/MY/d)>"
