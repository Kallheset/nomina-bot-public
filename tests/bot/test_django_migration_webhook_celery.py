import asyncio
from contextlib import contextmanager
import json
import os
import time
from urllib.parse import urlparse, urlunparse
from unittest.mock import Mock, patch

import django
import pytest
import redis
from django.test import RequestFactory, override_settings
from django.urls import resolve


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")
django.setup()


from django.conf import settings  # noqa: E402

try:
    parsed_broker = urlparse(settings.CELERY_BROKER_URL)
    REAL_WEBHOOK_BROKER_URL = urlunparse(parsed_broker._replace(path="/15"))
except Exception:
    REAL_WEBHOOK_BROKER_URL = "redis://localhost:6381/15"
WEBHOOK_QUEUE_NAME = "celery"
WEBHOOK_ACK_LATENCY_BUDGET_SECONDS = 0.050


@contextmanager
def celery_broker(url: str):
    from nomina.config.celery import app as celery_app

    previous_config = {
        "CELERY_BROKER_URL": celery_app.conf.broker_url,
        "CELERY_RESULT_BACKEND": celery_app.conf.result_backend,
        "CELERY_TASK_ALWAYS_EAGER": celery_app.conf.task_always_eager,
        "CELERY_TASK_DEFAULT_DELIVERY_MODE": celery_app.conf.task_default_delivery_mode,
    }
    celery_app.conf.update(
        CELERY_BROKER_URL=url,
        CELERY_RESULT_BACKEND=url,
        CELERY_TASK_ALWAYS_EAGER=False,
        CELERY_TASK_DEFAULT_DELIVERY_MODE="persistent",
    )
    try:
        yield
    finally:
        celery_app.conf.update(**previous_config)


def redis_broker_client(url: str = REAL_WEBHOOK_BROKER_URL) -> redis.Redis:
    client = redis.Redis.from_url(url)
    client.ping()
    return client


def queue_database_number(url: str) -> int:
    parsed = urlparse(url)
    return int(parsed.path.lstrip("/") or 0)


class FakeLifecycleApplication:
    bot = object()

    def __init__(self):
        self.processed_updates = []
        self.lifecycle = []

    async def initialize(self):
        self.lifecycle.append("initialize")

    async def start(self):
        self.lifecycle.append("start")

    async def process_update(self, update):
        self.processed_updates.append(update)

    async def stop(self):
        self.lifecycle.append("stop")

    async def shutdown(self):
        self.lifecycle.append("shutdown")


def test_telegram_webhook_url_resolves_to_django_bot_view():
    match = resolve("/webhook/telegram/")

    assert match.url_name == "telegram-webhook"
    assert match.func.__module__ == "nomina.bot.views"
    assert getattr(match.func, "csrf_exempt", False) is True


@override_settings(SECRET_TOKEN="expected-secret")
def test_telegram_webhook_rejects_invalid_secret_without_enqueueing():
    from nomina.bot.views import telegram_webhook

    request = RequestFactory().post(
        "/webhook/telegram/",
        data={"update_id": 1001},
        content_type="application/json",
        HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="wrong-secret",
    )

    with patch("nomina.bot.views.process_telegram_update.delay") as enqueue:
        response = telegram_webhook(request)

    assert response.status_code == 403
    enqueue.assert_not_called()


@override_settings(SECRET_TOKEN="expected-secret")
def test_telegram_webhook_uses_constant_time_secret_comparison():
    from nomina.bot.views import telegram_webhook

    request = RequestFactory().post(
        "/webhook/telegram/",
        data={"update_id": 1009},
        content_type="application/json",
        HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="expected-secret",
    )
    with (
        patch("nomina.bot.views.secrets.compare_digest", return_value=False) as compare,
        patch("nomina.bot.views.process_telegram_update.delay") as enqueue,
    ):
        response = telegram_webhook(request)

    assert response.status_code == 403
    compare.assert_called_once_with("expected-secret", "expected-secret")
    enqueue.assert_not_called()


@override_settings(SECRET_TOKEN="")
def test_telegram_webhook_rejects_empty_configured_secret_without_enqueueing():
    from nomina.bot.views import telegram_webhook

    request = RequestFactory().post(
        "/webhook/telegram/",
        data={"update_id": 1008},
        content_type="application/json",
        HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="",
    )

    with patch("nomina.bot.views.process_telegram_update.delay") as enqueue:
        response = telegram_webhook(request)

    assert response.status_code == 403
    assert response.content == b""
    enqueue.assert_not_called()


@override_settings(SECRET_TOKEN="expected-secret")
def test_telegram_webhook_acknowledges_valid_update_after_enqueueing():
    from nomina.bot.views import telegram_webhook

    payload = {
        "update_id": 1002,
        "message": {
            "message_id": 77,
            "date": 1716230400,
            "chat": {"id": 42, "type": "private"},
            "text": "/start",
        },
    }
    request = RequestFactory().post(
        "/webhook/telegram/",
        data=payload,
        content_type="application/json",
        HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="expected-secret",
    )

    with patch("nomina.bot.views.process_telegram_update.delay") as enqueue:
        response = telegram_webhook(request)

    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"
    assert json.loads(response.content) == {"ok": True, "queued": True}
    enqueue.assert_called_once_with(payload)


@pytest.mark.skipif(
    os.environ.get("GITHUB_ACTIONS") == "true", reason="Requires local Redis broker"
)
@override_settings(SECRET_TOKEN="expected-secret")
def test_telegram_webhook_persists_real_celery_message_without_blocking():
    from nomina.bot.tasks import process_telegram_update
    from nomina.bot.views import telegram_webhook

    broker = redis_broker_client()
    assert queue_database_number(REAL_WEBHOOK_BROKER_URL) == 15
    broker.flushdb()
    payload = {
        "update_id": 4242,
        "message": {
            "message_id": 171,
            "date": 1716230400,
            "chat": {"id": 42, "type": "private"},
            "text": "/start real broker",
        },
    }
    request = RequestFactory().post(
        "/webhook/telegram/",
        data=payload,
        content_type="application/json",
        HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="expected-secret",
    )

    with celery_broker(REAL_WEBHOOK_BROKER_URL):
        process_telegram_update.delay({"update_id": "connection-warmup"})
        broker.delete(WEBHOOK_QUEUE_NAME)
        started_at = time.perf_counter()
        response = telegram_webhook(request)
        elapsed_seconds = time.perf_counter() - started_at

    queued_messages = broker.lrange(WEBHOOK_QUEUE_NAME, 0, -1)

    assert response.status_code == 200
    assert json.loads(response.content) == {"ok": True, "queued": True}
    assert elapsed_seconds < WEBHOOK_ACK_LATENCY_BUDGET_SECONDS
    assert len(queued_messages) == 1
    message = json.loads(queued_messages[0])
    assert message["headers"]["task"] == "nomina.bot.process_telegram_update"
    assert message["properties"]["delivery_mode"] == 2


@override_settings(SECRET_TOKEN="expected-secret")
def test_telegram_webhook_only_accepts_post_requests():
    from nomina.bot.views import telegram_webhook

    request = RequestFactory().get(
        "/webhook/telegram/",
        HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="expected-secret",
    )

    with patch("nomina.bot.views.process_telegram_update.delay") as enqueue:
        response = telegram_webhook(request)

    assert response.status_code == 405
    assert response.headers["Allow"] == "POST"
    enqueue.assert_not_called()


def test_celery_task_delegates_payload_to_django_bot_application():
    from nomina.bot.tasks import process_telegram_update

    payload = {"update_id": 1003}

    with (
        patch(
            "nomina.bot.tasks._process_telegram_update_payload",
            new_callable=Mock,
            return_value="update-coroutine",
        ) as dispatch,
        patch("nomina.bot.tasks._run_bot_coroutine", return_value="processed") as run,
    ):
        result = process_telegram_update.run(payload)

    assert result == "processed"
    dispatch.assert_called_once_with(payload)
    run.assert_called_once_with("update-coroutine")


@pytest.mark.django_db
def test_celery_task_logs_failed_webhook_and_exits_cleanly():
    from nomina.bot.tasks import process_telegram_update
    from nomina.core.models import FailedWebhookLog

    payload = {
        "update_id": 1006,
        "message": {
            "message_id": 88,
            "chat": {"id": 42, "type": "private"},
            "text": "/dia broken",
        },
    }

    with patch(
        "nomina.bot.tasks._process_telegram_update_payload",
        new_callable=Mock,
        side_effect=ValueError("boom"),
    ) as dispatch:
        result = process_telegram_update.run(payload)

    dispatch.assert_called_once_with(payload)
    assert result == {"update_id": 1006, "status": "failed_logged"}

    failed_webhook = FailedWebhookLog.objects.get()
    assert failed_webhook.payload == payload
    assert "ValueError: boom" in failed_webhook.error
    assert failed_webhook.is_resolved is False


@pytest.mark.django_db
def test_celery_task_logs_failed_webhook_without_update_id():
    from nomina.bot.tasks import process_telegram_update
    from nomina.core.models import FailedWebhookLog

    payload = {"callback_query": {"id": "abc", "data": "broken"}}

    with patch(
        "nomina.bot.tasks._process_telegram_update_payload",
        new_callable=Mock,
        side_effect=RuntimeError("missing update id"),
    ):
        result = process_telegram_update.run(payload)

    assert result == {"update_id": None, "status": "failed_logged"}
    failed_webhook = FailedWebhookLog.objects.get()
    assert failed_webhook.payload == payload
    assert "RuntimeError: missing update id" in failed_webhook.error


def test_celery_task_retries_when_failed_webhook_log_cannot_be_persisted():
    from celery.exceptions import Retry
    from django.db import OperationalError

    from nomina.bot.tasks import process_telegram_update

    payload = {"update_id": 1007, "message": {"text": "/dia broken"}}

    with (
        patch(
            "nomina.bot.tasks._process_telegram_update_payload",
            new_callable=Mock,
            side_effect=ValueError("boom"),
        ),
        patch(
            "nomina.bot.tasks.FailedWebhookLog.objects.create",
            side_effect=OperationalError("database unavailable"),
        ),
        patch.object(process_telegram_update, "retry", side_effect=Retry()) as retry,
    ):
        with pytest.raises(Retry):
            process_telegram_update.run(payload)

    retry.assert_called_once()
    assert isinstance(retry.call_args.kwargs["exc"], OperationalError)


def test_task_async_runner_reuses_worker_event_loop_for_warm_bot_application():
    import asyncio

    import nomina.bot.tasks as bot_tasks

    if bot_tasks._bot_event_loop is not None:
        bot_tasks._bot_event_loop.close()
        bot_tasks._bot_event_loop = None

    loop_ids = []

    async def record_loop(label):
        loop_ids.append(id(asyncio.get_running_loop()))
        return label

    try:
        assert bot_tasks._run_bot_coroutine(record_loop("first")) == "first"
        assert bot_tasks._run_bot_coroutine(record_loop("second")) == "second"
    finally:
        if bot_tasks._bot_event_loop is not None:
            bot_tasks._bot_event_loop.close()
            bot_tasks._bot_event_loop = None

    assert loop_ids[0] == loop_ids[1]


def test_bot_application_processes_update_payload_with_ptb_application():
    import nomina.bot.application as bot_application

    bot_application._cached_application = None
    application = FakeLifecycleApplication()
    update = object()
    payload = {"update_id": 1004}

    with patch(
        "nomina.bot.application.Update.de_json", return_value=update
    ) as update_factory:
        result = bot_application.process_telegram_update_payload(
            payload, application_factory=lambda: application
        )

    assert result == {"update_id": 1004, "status": "processed"}
    update_factory.assert_called_once_with(payload, application.bot)
    assert application.processed_updates == [update]
    assert application.lifecycle == ["initialize", "start"]


def test_bot_application_defines_empty_worker_process_cache():
    import nomina.bot.application as bot_application

    bot_application._cached_application = None

    assert bot_application._cached_application is None


def test_bot_application_reuses_warm_ptb_application_for_multiple_payloads():
    import nomina.bot.application as bot_application

    bot_application._cached_application = None
    application = FakeLifecycleApplication()
    updates = [object(), object()]
    payloads = [{"update_id": 2001}, {"update_id": 2002}]
    factory_calls = []

    def application_factory():
        factory_calls.append("called")
        return application

    with patch(
        "nomina.bot.application.Update.de_json", side_effect=updates
    ) as update_factory:
        results = [
            bot_application.process_telegram_update_payload(
                payload, application_factory=application_factory
            )
            for payload in payloads
        ]

    assert results == [
        {"update_id": 2001, "status": "processed"},
        {"update_id": 2002, "status": "processed"},
    ]
    assert factory_calls == ["called"]
    assert update_factory.call_args_list[0].args == (payloads[0], application.bot)
    assert update_factory.call_args_list[1].args == (payloads[1], application.bot)
    assert application.processed_updates == updates
    assert application.lifecycle == ["initialize", "start"]


def test_bot_application_rejects_nested_event_loop_for_sync_dispatch():
    from nomina.bot.application import process_telegram_update_payload

    async def call_from_running_loop():
        return process_telegram_update_payload({"update_id": 1005})

    try:
        asyncio.run(call_from_running_loop())
    except RuntimeError as exc:
        assert "running event loop" in str(exc)
    else:
        raise AssertionError(
            "sync Celery dispatch must reject an already running event loop"
        )
