from __future__ import annotations

import copy
import json
from typing import Any

from asgiref.sync import sync_to_async
from telegram.ext import BasePersistence, PersistenceInput

from nomina.core.models import TelegramConversationState, TelegramPersistenceData


def _json_key(value: tuple[int | str, ...]) -> str:
    return json.dumps(list(value), separators=(",", ":"))


def _tuple_key(value: list[int | str]) -> tuple[int | str, ...]:
    return tuple(value)


class DjangoTelegramPersistence(BasePersistence[dict, dict, dict]):
    """Django DB-backed persistence for Telegram conversation state."""

    def __init__(self) -> None:
        super().__init__(
            store_data=PersistenceInput(
                bot_data=False,
                chat_data=False,
                user_data=True,
                callback_data=False,
            )
        )

    async def get_conversations(self, name: str) -> dict[tuple[int | str, ...], object]:
        return await sync_to_async(self._get_conversations, thread_sensitive=True)(name)

    def _get_conversations(self, name: str) -> dict[tuple[int | str, ...], object]:
        rows = TelegramConversationState.objects.filter(handler_name=name)
        return {
            _tuple_key(row.conversation_key): copy.deepcopy(row.state) for row in rows
        }

    async def update_conversation(
        self, name: str, key: tuple[int | str, ...], new_state: object | None
    ) -> None:
        await sync_to_async(self._update_conversation, thread_sensitive=True)(
            name, key, new_state
        )

    def _update_conversation(
        self, name: str, key: tuple[int | str, ...], new_state: object | None
    ) -> None:
        key_list = list(key)
        key_text = _json_key(key)
        if new_state is None:
            TelegramConversationState.objects.filter(
                handler_name=name,
                conversation_key_text=key_text,
            ).delete()
            return
        TelegramConversationState.objects.update_or_create(
            handler_name=name,
            conversation_key_text=key_text,
            defaults={"conversation_key": key_list, "state": new_state},
        )

    async def get_user_data(self) -> dict[int, dict[str, Any]]:
        return await sync_to_async(self._get_user_data, thread_sensitive=True)()

    def _get_user_data(self) -> dict[int, dict[str, Any]]:
        rows = TelegramPersistenceData.objects.filter(
            scope=TelegramPersistenceData.Scope.USER
        )
        return {int(row.scope_key): copy.deepcopy(row.data) for row in rows}

    async def update_user_data(self, user_id: int, data: dict[str, Any]) -> None:
        await sync_to_async(self._update_scoped_data, thread_sensitive=True)(
            TelegramPersistenceData.Scope.USER,
            str(user_id),
            data,
        )

    async def drop_user_data(self, user_id: int) -> None:
        await sync_to_async(self._delete_scoped_data, thread_sensitive=True)(
            TelegramPersistenceData.Scope.USER,
            str(user_id),
        )

    async def get_chat_data(self) -> dict[int, dict[str, Any]]:
        return {}

    async def update_chat_data(self, chat_id: int, data: dict[str, Any]) -> None:
        return None

    async def drop_chat_data(self, chat_id: int) -> None:
        return None

    async def get_bot_data(self) -> dict[str, Any]:
        return {}

    async def update_bot_data(self, data: dict[str, Any]) -> None:
        return None

    async def get_callback_data(self) -> None:
        return None

    async def update_callback_data(self, data: object) -> None:
        return None

    async def refresh_user_data(self, user_id: int, user_data: dict[str, Any]) -> None:
        fresh_data = await sync_to_async(self._get_scoped_data, thread_sensitive=True)(
            TelegramPersistenceData.Scope.USER,
            str(user_id),
        )
        user_data.clear()
        if fresh_data is not None:
            user_data.update(fresh_data)

    async def refresh_chat_data(self, chat_id: int, chat_data: dict[str, Any]) -> None:
        return None

    async def refresh_bot_data(self, bot_data: dict[str, Any]) -> None:
        return None

    async def flush(self) -> None:
        return None

    def _update_scoped_data(
        self, scope: str, scope_key: str, data: dict[str, Any]
    ) -> None:
        TelegramPersistenceData.objects.update_or_create(
            scope=scope,
            scope_key=scope_key,
            defaults={"data": copy.deepcopy(data)},
        )

    def _delete_scoped_data(self, scope: str, scope_key: str) -> None:
        TelegramPersistenceData.objects.filter(
            scope=scope, scope_key=scope_key
        ).delete()

    def _get_scoped_data(self, scope: str, scope_key: str) -> dict[str, Any] | None:
        row = TelegramPersistenceData.objects.filter(
            scope=scope,
            scope_key=scope_key,
        ).first()
        if row is None:
            return None
        return copy.deepcopy(row.data)
