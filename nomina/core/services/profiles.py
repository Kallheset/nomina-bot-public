from __future__ import annotations

from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.db import transaction

from nomina.core.models import TelegramProfile

__all__ = [
    "TelegramProfile",
    "User",
    "generate_telegram_deep_link",
    "get_or_create_user",
    "get_user_by_telegram_chat_id",
    "link_telegram_profile",
    "_available_auth_username",
]


def _available_auth_username(telegram_id: int, username: str | None = None) -> str:
    base_username = username or f"telegram_{telegram_id}"
    candidate = base_username
    suffix = 1
    while User.objects.filter(username=candidate).exists():
        candidate = f"{base_username}_{telegram_id}_{suffix}"
        suffix += 1
    return candidate


def get_user_by_telegram_chat_id(telegram_chat_id: int) -> User | None:
    profile = (
        TelegramProfile.objects.select_related("user")
        .filter(telegram_chat_id=telegram_chat_id)
        .first()
    )
    return profile.user if profile else None


@transaction.atomic
def generate_telegram_deep_link(user: User, bot_username: str) -> str:
    profile, _ = TelegramProfile.objects.select_for_update().get_or_create(user=user)
    profile.link_uuid = uuid4()
    profile.save(update_fields=["link_uuid", "updated_at"])
    return f"https://t.me/{bot_username}?start={profile.link_uuid}"


@transaction.atomic
def link_telegram_profile(
    link_uuid: UUID, telegram_chat_id: int, telegram_username: str | None = None
) -> User | None:
    profile = (
        TelegramProfile.objects.select_for_update()
        .select_related("user")
        .filter(link_uuid=link_uuid)
        .first()
    )
    if profile is None:
        return None

    already_linked = (
        TelegramProfile.objects.select_for_update()
        .filter(telegram_chat_id=telegram_chat_id)
        .exclude(pk=profile.pk)
        .exists()
    )
    if already_linked:
        return None

    profile.telegram_chat_id = telegram_chat_id
    profile.telegram_username = telegram_username
    profile.link_uuid = None
    profile.save(
        update_fields=[
            "telegram_chat_id",
            "telegram_username",
            "link_uuid",
            "updated_at",
        ]
    )
    return profile.user


@transaction.atomic
def get_or_create_user(telegram_id: int, username: str | None = None) -> User:
    existing = get_user_by_telegram_chat_id(telegram_id)
    if existing is not None:
        return existing

    user = get_user_model().objects.create_user(
        username=_available_auth_username(telegram_id, username)
    )
    TelegramProfile.objects.create(
        user=user,
        telegram_chat_id=telegram_id,
        telegram_username=username,
    )
    return user
