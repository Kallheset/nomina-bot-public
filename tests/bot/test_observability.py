from contextlib import contextmanager
from unittest.mock import Mock, patch


class FakeLifecycleApplication:
    bot = object()

    def __init__(self):
        self.events = []

    async def initialize(self):
        self.events.append("initialize")

    async def start(self):
        self.events.append("start")

    async def process_update(self, update):
        self.events.append(("process", update))


class FakeTelegramUser:
    id = 987654


class FakeUpdate:
    effective_user = FakeTelegramUser()


def test_bind_telegram_context_binds_effective_user_and_resets_own_context(monkeypatch):
    from nomina.bot import observability

    bound_contexts = []
    sentry_users = []
    resets = []

    def bind_contextvars(**kwargs):
        bound_contexts.append(kwargs)
        return {"telegram_id": "token"}

    monkeypatch.setattr(
        observability.structlog.contextvars,
        "bind_contextvars",
        bind_contextvars,
    )
    monkeypatch.setattr(
        observability.structlog.contextvars,
        "reset_contextvars",
        lambda **kwargs: resets.append(kwargs),
    )
    monkeypatch.setattr(
        observability.sentry_sdk,
        "set_user",
        lambda user: sentry_users.append(user),
    )

    with observability.bind_telegram_context(FakeUpdate()):
        assert bound_contexts == [{"telegram_id": "987654"}]
        assert sentry_users == [{"id": "987654"}]

    assert sentry_users == [{"id": "987654"}, None]
    assert resets == [{"telegram_id": "token"}]


def test_bind_telegram_context_omits_missing_effective_user(monkeypatch):
    from nomina.bot import observability

    bound_contexts = []
    sentry_users = []
    resets = []
    update = Mock(effective_user=None)

    monkeypatch.setattr(
        observability.structlog.contextvars,
        "bind_contextvars",
        lambda **kwargs: bound_contexts.append(kwargs),
    )
    monkeypatch.setattr(
        observability.structlog.contextvars,
        "reset_contextvars",
        lambda **kwargs: resets.append(kwargs),
    )
    monkeypatch.setattr(
        observability.sentry_sdk,
        "set_user",
        lambda user: sentry_users.append(user),
    )

    with observability.bind_telegram_context(update):
        assert bound_contexts == []

    assert sentry_users == [None]
    assert resets == [{}]


def test_bot_application_wraps_update_processing_with_telegram_context():
    import nomina.bot.application as bot_application

    bot_application._cached_application = None
    application = FakeLifecycleApplication()
    update = object()
    payload = {"update_id": 3001}
    context_events = []

    @contextmanager
    def fake_bind_telegram_context(received_update):
        context_events.append(("enter", received_update, list(application.events)))
        yield
        context_events.append(("exit", received_update, list(application.events)))

    with (
        patch("nomina.bot.application.Update.de_json", return_value=update),
        patch(
            "nomina.bot.application.bind_telegram_context",
            side_effect=fake_bind_telegram_context,
        ),
    ):
        result = bot_application.process_telegram_update_payload(
            payload, application_factory=lambda: application
        )

    assert result == {"update_id": 3001, "status": "processed"}
    assert context_events == [
        ("enter", update, ["initialize", "start"]),
        ("exit", update, ["initialize", "start", ("process", update)]),
    ]
