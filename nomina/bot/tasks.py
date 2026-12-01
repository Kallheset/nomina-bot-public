import asyncio
import logging
import traceback
from datetime import date, timedelta
from collections.abc import Coroutine, Iterator
from typing import Any

from celery import Task
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone
from telegram.error import RetryAfter

from nomina.config.celery import app

from nomina.bot.application import _process_telegram_update_payload
from nomina.bot.application import build_application
from nomina.bot.messages import format_weekly_report_message
from nomina.core.models import (
    FailedWebhookLog,
    ReportDispatchLog,
    TelegramProfile,
    User,
)
from nomina.core.services import (
    build_weekly_report_payload,
)


logger = logging.getLogger(__name__)
FAILURE_REASON_MAX_LENGTH = 1000
IN_PROGRESS_STALE_AFTER = timedelta(minutes=15)
WEEKLY_REPORT_QUEUE_CHUNK_SIZE = 200

_bot_event_loop: asyncio.AbstractEventLoop | None = None


def _get_bot_event_loop() -> asyncio.AbstractEventLoop:
    global _bot_event_loop

    if _bot_event_loop is None or _bot_event_loop.is_closed():
        _bot_event_loop = asyncio.new_event_loop()
    return _bot_event_loop


def _run_bot_coroutine(coroutine: Coroutine[Any, Any, Any]) -> Any:
    loop = _get_bot_event_loop()
    if loop.is_running():
        raise RuntimeError("bot task event loop is already running")
    return loop.run_until_complete(coroutine)


@app.task(name="nomina.bot.celery_smoke_check")
def celery_smoke_check() -> dict[str, str]:
    return {"status": "ok", "worker": "celery"}


@app.task(bind=True, ignore_result=True, name="nomina.bot.process_telegram_update")
def process_telegram_update(self, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _run_bot_coroutine(_process_telegram_update_payload(payload))
    except OperationalError as exc:
        logger.exception(
            "Telegram webhook processing hit a database error; retrying update_id=%s",
            payload.get("update_id"),
        )
        raise self.retry(exc=exc) from exc
    except Exception as exc:
        try:
            FailedWebhookLog.objects.create(
                payload=payload,
                error="".join(
                    traceback.format_exception(type(exc), exc, exc.__traceback__)
                ),
            )
        except OperationalError as log_exc:
            logger.exception(
                "Failed to store Telegram webhook DLQ entry; retrying update_id=%s",
                payload.get("update_id"),
            )
            raise self.retry(exc=log_exc) from log_exc
        logger.exception(
            "Telegram webhook processing failed; payload stored in DLQ update_id=%s",
            payload.get("update_id"),
        )
        return {"update_id": payload.get("update_id"), "status": "failed_logged"}


def _previous_week_start(today: date | None = None) -> date:
    current = today or timezone.localdate()
    return current - timedelta(days=current.weekday() + 7)


def _failure_reason(exc: BaseException) -> str:
    reason = f"{exc.__class__.__name__}: {exc}"
    return reason[:FAILURE_REASON_MAX_LENGTH]


def _mark_weekly_report_failed(
    user_id: int, week_start_iso: str, exc: BaseException
) -> None:
    week_start = date.fromisoformat(week_start_iso)
    user = User.objects.get(id=user_id)
    reason = _failure_reason(exc)
    ReportDispatchLog.objects.update_or_create(
        user=user,
        period_start=week_start,
        report_type=ReportDispatchLog.ReportType.WEEKLY,
        defaults={
            "status": ReportDispatchLog.Status.FAILED,
            "failure_reason": reason,
            "failed_at": timezone.now(),
            "sent_at": None,
        },
    )
    logger.exception(
        "Weekly Telegram report dispatch failed for user_id=%s period_start=%s: %s",
        user_id,
        week_start,
        reason,
    )


def _mark_weekly_report_retryable(
    lookup: dict[str, object], exc: BaseException
) -> None:
    ReportDispatchLog.objects.filter(**lookup).update(
        status=ReportDispatchLog.Status.FAILED,
        failure_reason=_failure_reason(exc),
        failed_at=timezone.now(),
        sent_at=None,
    )


def _mark_weekly_report_retry_pending(
    lookup: dict[str, object], exc: BaseException
) -> None:
    ReportDispatchLog.objects.filter(**lookup).update(
        status=ReportDispatchLog.Status.IN_PROGRESS,
        failure_reason=_failure_reason(exc),
        failed_at=None,
        sent_at=None,
    )


def _in_progress_is_stale(dispatch_log: ReportDispatchLog, now) -> bool:
    return (
        dispatch_log.failed_at is not None
        and dispatch_log.failed_at <= now - IN_PROGRESS_STALE_AFTER
    )


def _linked_weekly_report_profiles() -> Iterator[TelegramProfile]:
    return (
        TelegramProfile.objects.select_related("user")
        .filter(telegram_chat_id__isnull=False)
        .order_by("user_id")
        .iterator(chunk_size=WEEKLY_REPORT_QUEUE_CHUNK_SIZE)
    )


class WeeklyReportDispatchTask(Task):
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        kwargs = kwargs or {}
        user_id = args[0] if args and len(args) >= 1 else kwargs.get("user_id")
        week_start_iso = (
            args[1] if args and len(args) >= 2 else kwargs.get("week_start_iso")
        )
        if user_id is not None and week_start_iso is not None:
            try:
                _mark_weekly_report_failed(user_id, week_start_iso, exc)
            except Exception as e:
                logger.exception(
                    "Failed to record weekly report dispatch failure for task_id=%s: %s",
                    task_id,
                    e,
                )
        super().on_failure(exc, task_id, args, kwargs, einfo)


@app.task(name="nomina.bot.schedule_weekly_reports")
def schedule_weekly_reports(week_start: str | None = None) -> dict[str, Any]:
    selected_week_start = (
        date.fromisoformat(week_start) if week_start else _previous_week_start()
    )
    week_start_iso = selected_week_start.isoformat()
    queued = 0
    for index, profile in enumerate(_linked_weekly_report_profiles()):
        user = profile.user
        dispatch_weekly_report.apply_async(
            args=[user.id, week_start_iso],
            countdown=round(index * 0.1, 1),
        )
        queued += 1
    return {"week_start": week_start_iso, "queued": queued}


async def _send_weekly_report_message(chat_id: int, text: str) -> None:
    application = build_application()
    await application.bot.send_message(
        chat_id=chat_id, text=text, parse_mode="Markdown"
    )


@app.task(
    base=WeeklyReportDispatchTask,
    bind=True,
    name="nomina.bot.dispatch_weekly_report",
    max_retries=3,
)
def dispatch_weekly_report(self, user_id: int, week_start_iso: str) -> dict[str, Any]:
    is_celery_retry = self.request.retries > 0
    week_start = date.fromisoformat(week_start_iso)
    user = User.objects.get(id=user_id)
    profile = TelegramProfile.objects.filter(user=user).first()
    if profile is None or profile.telegram_chat_id is None:
        return {"user_id": user_id, "status": "skipped_unlinked"}
    lookup = {
        "user": user,
        "period_start": week_start,
        "report_type": ReportDispatchLog.ReportType.WEEKLY,
    }
    existing_log = ReportDispatchLog.objects.filter(
        **lookup,
        status__in=[
            ReportDispatchLog.Status.SENT,
            ReportDispatchLog.Status.IN_PROGRESS,
        ],
    ).first()
    now = timezone.now()
    if existing_log and (
        existing_log.status == ReportDispatchLog.Status.SENT
        or (
            existing_log.status == ReportDispatchLog.Status.IN_PROGRESS
            and not is_celery_retry
            and not _in_progress_is_stale(existing_log, now)
        )
    ):
        return {"user_id": user_id, "status": "skipped"}

    try:
        try:
            with transaction.atomic():
                dispatch_log, created = (
                    ReportDispatchLog.objects.select_for_update().get_or_create(
                        **lookup,
                        defaults={
                            "status": ReportDispatchLog.Status.IN_PROGRESS,
                            "sent_at": None,
                            "failure_reason": None,
                            "failed_at": timezone.now(),
                        },
                    )
                )
                now = timezone.now()
                if not created and (
                    dispatch_log.status == ReportDispatchLog.Status.SENT
                    or (
                        dispatch_log.status == ReportDispatchLog.Status.IN_PROGRESS
                        and not is_celery_retry
                        and not _in_progress_is_stale(dispatch_log, now)
                    )
                ):
                    return {"user_id": user_id, "status": "skipped"}
                if not created:
                    dispatch_log.status = ReportDispatchLog.Status.IN_PROGRESS
                    dispatch_log.sent_at = None
                    dispatch_log.failure_reason = None
                    dispatch_log.failed_at = now
                    dispatch_log.save(
                        update_fields=[
                            "status",
                            "sent_at",
                            "failure_reason",
                            "failed_at",
                        ]
                    )

            payload = build_weekly_report_payload(user_id, week_start)
            message = format_weekly_report_message(payload)
            _run_bot_coroutine(
                _send_weekly_report_message(profile.telegram_chat_id, message)
            )
        except RetryAfter as exc:
            _mark_weekly_report_retry_pending(lookup, exc)
            delay = (
                exc.retry_after.total_seconds()
                if isinstance(exc.retry_after, timedelta)
                else float(exc.retry_after)
            )
            raise self.retry(countdown=delay, exc=exc) from exc
        except Exception as exc:
            _mark_weekly_report_retryable(lookup, exc)
            raise
    except IntegrityError:
        return {"user_id": user_id, "status": "skipped"}

    try:
        with transaction.atomic():
            ReportDispatchLog.objects.update_or_create(
                **lookup,
                defaults={
                    "status": ReportDispatchLog.Status.SENT,
                    "sent_at": timezone.now(),
                    "failure_reason": None,
                    "failed_at": None,
                },
            )
    except IntegrityError:
        return {"user_id": user_id, "status": "skipped"}

    return {"user_id": user_id, "status": "sent"}
