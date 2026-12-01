from nomina.config.celery import app


def test_celery_smoke_check_is_registered_with_operational_task_name():
    from nomina.bot.tasks import celery_smoke_check

    registered_task = app.tasks["nomina.bot.celery_smoke_check"]
    assert registered_task.name == "nomina.bot.celery_smoke_check"
    assert registered_task.run is celery_smoke_check.run


def test_celery_smoke_check_returns_worker_readiness_payload():
    from nomina.bot.tasks import celery_smoke_check

    assert celery_smoke_check.run() == {"status": "ok", "worker": "celery"}
