import asyncio
import logging
from collections.abc import Iterator

from django.dispatch import receiver

from nomina.bot.application import build_application
from nomina.bot.messages import format_fliits_sync_error, format_fliits_sync_summary
from nomina.core.models import TelegramProfile
from nomina.core.services.sync import SyncSummary
from nomina.core.tasks import fliits_sync_completed, fliits_sync_failed

logger = logging.getLogger(__name__)


def _linked_admin_profiles() -> Iterator[TelegramProfile]:
    return (
        TelegramProfile.objects.select_related("user")
        .filter(telegram_chat_id__isnull=False, user__is_staff=True)
        .order_by("user_id")
        .iterator()
    )


def _send_message(chat_id: int, text: str) -> None:
    application = build_application()
    asyncio.run(
        application.bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown")
    )


def _notify(text: str) -> int:
    delivered = 0
    for profile in _linked_admin_profiles():
        try:
            _send_message(profile.telegram_chat_id, text)
        except Exception as exc:
            logger.warning(
                "FLiiTS notification failed for one administrator",
                extra={"error_type": type(exc).__name__},
            )
            continue
        delivered += 1
    return delivered


def notify_fliits_sync(summary: SyncSummary) -> int:
    return _notify(format_fliits_sync_summary(summary))


def notify_fliits_sync_error(error: BaseException) -> int:
    return _notify(format_fliits_sync_error(error))


@receiver(fliits_sync_completed)
def dispatch_fliits_sync_summary(*, summary: SyncSummary, **_) -> int:
    return notify_fliits_sync(summary)


@receiver(fliits_sync_failed)
def dispatch_fliits_sync_error(*, error: BaseException, **_) -> int:
    return notify_fliits_sync_error(error)
