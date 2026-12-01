import os
from logging.config import dictConfig

from celery import Celery
from celery.schedules import crontab
from celery.signals import setup_logging, task_postrun, task_prerun
import structlog


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")

app = Celery("nomina")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    "weekly-reports-monday-1000": {
        "task": "nomina.bot.schedule_weekly_reports",
        "schedule": crontab(minute=0, hour=10, day_of_week="monday"),
    },
    "sync-fliits-daily-1735": {
        "task": "nomina.core.sync_fliits_daily_records",
        "schedule": crontab(minute=35, hour=17),
    },
}


@setup_logging.connect
def use_django_logging(**_: object) -> None:
    """Keep Django's LOGGING in the worker instead of Celery's own setup.

    Without a receiver Celery reconfigures logging and the "celery" logger is
    left with propagate=False and no handlers, so worker and task events
    ("ready", "received", "succeeded") were never written.
    """
    from django.conf import settings

    dictConfig(settings.LOGGING)


@task_prerun.connect
def bind_celery_task_context(
    *,
    task_id: str | None = None,
    task: object | None = None,
    sender: object | None = None,
    task_name: str | None = None,
    **_: object,
) -> None:
    structlog.contextvars.clear_contextvars()
    resolved_task_name = (
        task_name or getattr(sender, "name", None) or getattr(task, "name", None)
    )
    context = {}
    if task_id is not None:
        context["task_id"] = str(task_id)
    if resolved_task_name is not None:
        context["task_name"] = str(resolved_task_name)

    if context:
        structlog.contextvars.bind_contextvars(**context)


@task_postrun.connect
def clear_celery_task_context(**_: object) -> None:
    structlog.contextvars.clear_contextvars()
