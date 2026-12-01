from __future__ import annotations

import importlib

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import models

from nomina.core import services
from nomina.core.models import TelegramProfile


DOMAIN_MODELS = [
    "DailyRecord",
    "WeeklyBonus",
    "MonthlyRanking",
    "WeeklyTarget",
    "Anticipo",
    "NominaRecord",
    "ReportDispatchLog",
]


@pytest.mark.django_db
def test_telegram_profile_links_auth_user_to_telegram_identity():
    auth_user = get_user_model().objects.create_user(username="driver")

    profile = TelegramProfile.objects.create(
        user=auth_user,
        telegram_chat_id=123456789,
        telegram_username="driver_tg",
    )

    assert profile.user == auth_user
    assert auth_user.telegram_profile == profile
    assert profile.telegram_chat_id == 123456789
    assert profile.telegram_username == "driver_tg"
    assert profile.link_uuid is None
    assert TelegramProfile._meta.db_table == "telegram_profiles"
    assert TelegramProfile._meta.get_field("telegram_chat_id").unique is True


def test_domain_user_foreign_keys_target_django_auth_user_model():
    auth_user_model = get_user_model()

    for model_name in DOMAIN_MODELS:
        field = apps.get_model("core", model_name)._meta.get_field("user")

        assert isinstance(field, models.ForeignKey)
        assert field.remote_field.model is auth_user_model
        assert field.null is False


@pytest.mark.django_db
def test_get_user_by_telegram_chat_id_returns_linked_auth_user():
    auth_user = get_user_model().objects.create_user(username="linked-driver")
    TelegramProfile.objects.create(user=auth_user, telegram_chat_id=987654321)

    result = services.get_user_by_telegram_chat_id(987654321)

    assert result == auth_user


@pytest.mark.django_db
def test_get_user_by_telegram_chat_id_returns_none_for_unlinked_chat():
    get_user_model().objects.create_user(username="other-driver")

    result = services.get_user_by_telegram_chat_id(111222333)

    assert result is None


@pytest.mark.django_db
def test_get_or_create_user_preserves_legacy_bot_contract_with_auth_user_profile():
    first = services.get_or_create_user(444555666, "contract_driver")
    second = services.get_or_create_user(444555666, "ignored")

    assert first == second
    assert first.username == "contract_driver"
    assert first.telegram_profile.telegram_chat_id == 444555666
    assert first.telegram_profile.telegram_username == "contract_driver"


def test_multi_user_identity_migration_declares_auth_dependency_and_data_step():
    migration = importlib.import_module(
        "nomina.core.migrations.0011_multi_user_identity"
    ).Migration

    operation_types = {type(operation).__name__ for operation in migration.operations}

    assert ("auth", "0012_alter_user_first_name_max_length") in migration.dependencies
    assert "CreateModel" in operation_types
    assert "RunPython" in operation_types
    assert "AlterField" in operation_types
