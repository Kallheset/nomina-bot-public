from __future__ import annotations

from decimal import Decimal
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import importlib
import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse
from telegram import Message, Update, User

from nomina.core.models import DailyRecord, TelegramProfile
from nomina.core.services import DiaInput, create_or_update


pytestmark = pytest.mark.django_db


def _make_update(*, text: str, user_id: int, username: str = "telegram_user"):
    tg_user = MagicMock(spec=User)
    tg_user.id = user_id
    tg_user.username = username

    message = MagicMock(spec=Message)
    message.text = text
    message.reply_text = AsyncMock()

    update = MagicMock(spec=Update)
    update.effective_user = tg_user
    update.message = message
    update.effective_message = message

    context = SimpleNamespace(
        args=text.split()[1:], user_data={}, chat_data={}, bot_data={}
    )
    return update, context


def test_data_migration_helpers_create_primary_admin_when_missing():
    migration = importlib.import_module(
        "nomina.core.migrations.0011_multi_user_identity"
    )
    AuthUser = get_user_model()

    admin = migration._get_or_create_primary_admin(AuthUser)

    assert admin.username == "admin"
    assert admin.is_staff is True
    assert admin.is_superuser is True
    assert admin.has_usable_password() is False


def test_data_migration_preserves_distinct_legacy_user_ownership():
    migration = importlib.import_module(
        "nomina.core.migrations.0011_multi_user_identity"
    )
    AuthUser = get_user_model()

    legacy_users = [
        SimpleNamespace(id=101, username="alice", telegram_id=111, created_at=None),
        SimpleNamespace(id=202, username="bob", telegram_id=222, created_at=None),
    ]
    profile_creates = []
    sql_updates = []

    class LegacyUserManager:
        def order_by(self, *_args):
            return legacy_users

    class LegacyUser:
        objects = LegacyUserManager()

    class TelegramProfileManager:
        def get_or_create(self, *, user, defaults):
            profile_creates.append((user.username, defaults))
            return SimpleNamespace(user=user, **defaults), True

    class TelegramProfile:
        objects = TelegramProfileManager()

    class FakeApps:
        def get_model(self, app_label, model_name):
            if (app_label, model_name) == ("auth", "User"):
                return AuthUser
            if (app_label, model_name) == ("core", "User"):
                return LegacyUser
            if (app_label, model_name) == ("core", "TelegramProfile"):
                return TelegramProfile
            raise LookupError(f"Unexpected model: {app_label}.{model_name}")

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_exc_info):
            return False

        def execute(self, sql, params):
            sql_updates.append((sql, params))

    schema_editor = SimpleNamespace(connection=SimpleNamespace(cursor=lambda: Cursor()))

    migration._copy_legacy_users_to_auth(FakeApps(), schema_editor)

    alice = AuthUser.objects.get(username="alice")
    bob = AuthUser.objects.get(username="bob")
    admin = AuthUser.objects.get(username="admin")

    assert alice.id != bob.id
    assert alice.id != admin.id
    assert bob.id != admin.id
    assert alice.is_superuser is False
    assert bob.is_superuser is False
    assert [
        (username, defaults["telegram_chat_id"])
        for username, defaults in profile_creates
    ] == [
        ("alice", 111),
        ("bob", 222),
    ]
    assert {tuple(params) for _sql, params in sql_updates} == {
        (alice.id, 101),
        (bob.id, 202),
    }
    assert len(sql_updates) == len(migration.DOMAIN_USER_TABLES) * 2


def test_tenant_isolation_keeps_driver_dashboard_records_separate():
    user_model = get_user_model()
    driver = user_model.objects.create_user(username="driver", password="pass12345")
    other = user_model.objects.create_user(username="other")
    create_or_update(
        driver.id,
        date(2026, 6, 1),
        DiaInput(total_pedidos=20, agrupados=Decimal("4")),
    )
    create_or_update(
        other.id,
        date(2026, 6, 1),
        DiaInput(total_pedidos=99, agrupados=Decimal("9")),
    )

    client = Client()
    client.login(username="driver", password="pass12345")

    response = client.get(
        reverse("dashboard-weekly-partial"),
        {"user_id": driver.id, "week_start": "2026-06-01"},
    )

    html = response.content.decode()
    assert response.status_code == 200
    assert "20" in html
    assert "99" not in html


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@override_settings(TELEGRAM_BOT_USERNAME="PayrollBot")
async def test_signup_dashboard_link_and_bot_command_flow():
    from asgiref.sync import sync_to_async
    from nomina.bot.handlers import semana_handler, start_handler

    client = Client()
    signup_response = await sync_to_async(client.post)(
        reverse("signup"),
        data={
            "username": "flow_driver",
            "password1": "StrongPass123!",
            "password2": "StrongPass123!",
        },
    )
    assert signup_response.status_code == 302

    link_response = await sync_to_async(client.post)(reverse("dashboard-link-telegram"))
    assert link_response.status_code == 200
    deep_link = link_response.json()["telegram_link"]
    link_uuid = deep_link.rsplit("=", 1)[1]

    start_update, start_context = _make_update(
        text=f"/start {link_uuid}", user_id=808080, username="flow_tg"
    )
    await start_handler(start_update, start_context)

    user = await sync_to_async(get_user_model().objects.get)(username="flow_driver")
    profile = await sync_to_async(TelegramProfile.objects.get)(user=user)
    assert profile.telegram_chat_id == 808080
    assert profile.link_uuid is None
    assert "vinculada" in start_update.message.reply_text.call_args[0][0]

    await sync_to_async(create_or_update)(
        user.id,
        date.today(),
        DiaInput(total_pedidos=18, agrupados=Decimal("3")),
    )
    command_update, command_context = _make_update(text="/semana", user_id=808080)
    await semana_handler(command_update, command_context)

    record_exists = await sync_to_async(
        lambda: DailyRecord.objects.filter(user=user, total_pedidos=18).exists()
    )()
    assert command_update.message.reply_text.call_args is not None
    assert record_exists is True
