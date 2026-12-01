from __future__ import annotations

from uuid import UUID

import pytest
from django.contrib.auth import get_user_model

from nomina.core import services
from nomina.core.models import TelegramProfile


pytestmark = pytest.mark.django_db


def test_generate_telegram_deep_link_creates_profile_token_for_user_without_profile():
    user = get_user_model().objects.create_user(username="new-link-user")

    deep_link = services.generate_telegram_deep_link(user, "PayrollBot")

    profile = TelegramProfile.objects.get(user=user)
    assert profile.telegram_chat_id is None
    assert isinstance(profile.link_uuid, UUID)
    assert deep_link == f"https://t.me/PayrollBot?start={profile.link_uuid}"


def test_generate_telegram_deep_link_rotates_existing_token_without_unlinking_chat():
    user = get_user_model().objects.create_user(username="linked-user")
    profile = TelegramProfile.objects.create(user=user, telegram_chat_id=555111222)

    first_link = services.generate_telegram_deep_link(user, "PayrollBot")
    first_uuid = TelegramProfile.objects.get(user=user).link_uuid
    second_link = services.generate_telegram_deep_link(user, "PayrollBot")

    profile.refresh_from_db()
    assert profile.telegram_chat_id == 555111222
    assert profile.link_uuid != first_uuid
    assert first_link != second_link
    assert second_link == f"https://t.me/PayrollBot?start={profile.link_uuid}"


def test_link_telegram_profile_rejects_chat_id_already_linked_to_another_profile():
    owner = get_user_model().objects.create_user(username="owner")
    other = get_user_model().objects.create_user(username="other")
    TelegramProfile.objects.create(user=owner, telegram_chat_id=700700)
    link = services.generate_telegram_deep_link(other, "PayrollBot")
    link_uuid = UUID(link.rsplit("=", 1)[1])

    result = services.link_telegram_profile(link_uuid, 700700, "taken")

    other_profile = TelegramProfile.objects.get(user=other)
    assert result is None
    assert other_profile.telegram_chat_id is None
    assert other_profile.link_uuid == link_uuid
