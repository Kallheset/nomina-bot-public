def test_celery_task_prerun_binds_task_context(monkeypatch):
    from nomina.config import celery as celery_config

    bound_contexts = []
    monkeypatch.setattr(
        celery_config.structlog.contextvars,
        "bind_contextvars",
        lambda **kwargs: bound_contexts.append(kwargs),
    )

    celery_config.bind_celery_task_context(
        task_id="task-123",
        task=object(),
        args=(),
        kwargs={},
        sender=object(),
        task_name="nomina.bot.process_telegram_update",
    )

    assert bound_contexts == [
        {
            "task_id": "task-123",
            "task_name": "nomina.bot.process_telegram_update",
        }
    ]


def test_celery_task_prerun_falls_back_to_sender_name(monkeypatch):
    from nomina.config import celery as celery_config

    class Sender:
        name = "nomina.bot.celery_smoke_check"

    bound_contexts = []
    monkeypatch.setattr(
        celery_config.structlog.contextvars,
        "bind_contextvars",
        lambda **kwargs: bound_contexts.append(kwargs),
    )

    celery_config.bind_celery_task_context(
        task_id="task-456",
        task=object(),
        args=(),
        kwargs={},
        sender=Sender(),
    )

    assert bound_contexts == [
        {"task_id": "task-456", "task_name": "nomina.bot.celery_smoke_check"}
    ]


def test_celery_task_postrun_clears_task_context(monkeypatch):
    from nomina.config import celery as celery_config

    clears = []
    monkeypatch.setattr(
        celery_config.structlog.contextvars,
        "clear_contextvars",
        lambda: clears.append("clear"),
    )

    celery_config.clear_celery_task_context(task_id="task-123")

    assert clears == ["clear"]
