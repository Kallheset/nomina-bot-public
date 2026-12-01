from django.contrib.auth import get_user_model
from django.conf import settings
from django.dispatch import Signal

from nomina.config.celery import app
from nomina.core.services.email_parser import IMAPEmailDistanceExtractor
from nomina.core.services.sync import FliitsSyncService, SyncSummary


fliits_sync_completed = Signal()
fliits_sync_failed = Signal()


def build_fliits_sync_service(user_id: int | None = None) -> FliitsSyncService:
    User = get_user_model()
    if user_id is not None:
        user = User.objects.filter(id=user_id).first()
        if user is None:
            raise RuntimeError("Requested FLiiTS sync user is unavailable")
    else:
        target_username = getattr(settings, "SYNC_USERNAME", "")
        if not target_username:
            raise RuntimeError("SYNC_USERNAME must configure the FLiiTS sync target")
        user = User.objects.filter(username=target_username).first()
        if user is None:
            raise RuntimeError("Configured FLiiTS sync user is unavailable")

    return FliitsSyncService(
        user_id=user.id,
        distance_extractor=IMAPEmailDistanceExtractor(
            host=settings.IMAP_HOST,
            port=settings.IMAP_PORT,
            username=settings.IMAP_USERNAME,
            password=settings.IMAP_PASSWORD,
            allowed_sender_domain=settings.IMAP_FLIITS_SENDER_DOMAIN,
            trusted_authserv_id=settings.IMAP_TRUSTED_AUTHSERV_ID,
        ),
    )


def run_fliits_sync(
    *, user_id: int | None = None, days: int = 14, dry_run: bool = False
) -> SyncSummary:
    return build_fliits_sync_service(user_id=user_id).sync(days=days, dry_run=dry_run)


class _NotifyOnFinalFailureTask(app.Task):
    """Celery calls on_failure only once retries are exhausted, never per retry."""

    def on_failure(self, exc, task_id, args, kwargs, einfo) -> None:
        fliits_sync_failed.send_robust(sender=self, error=exc)


@app.task(
    bind=True,
    base=_NotifyOnFinalFailureTask,
    name="nomina.core.sync_fliits_daily_records",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=3,
    soft_time_limit=120,
    time_limit=150,
)
def sync_fliits_daily_records_task(_) -> dict[str, int]:
    summary = run_fliits_sync(days=14, dry_run=False)
    fliits_sync_completed.send_robust(
        sender=sync_fliits_daily_records_task, summary=summary
    )
    return {
        "updated": len(summary.updated_dates),
        "skipped": len(summary.skipped_locked_dates),
        "dry_run": len(summary.dry_run_dates),
        "updated_target_weeks": len(summary.updated_target_weeks),
        "skipped_locked_target_weeks": len(summary.skipped_locked_target_weeks),
        "dry_run_target_weeks": len(summary.dry_run_target_weeks),
    }
