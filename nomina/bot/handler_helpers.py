from datetime import date, timedelta
from functools import partial

from asgiref.sync import sync_to_async
from telegram import Update

from nomina.core import services


async def _db(func, *args, **kwargs):
    return await sync_to_async(partial(func, *args, **kwargs), thread_sensitive=True)()


async def _user_from_update(update: Update):
    tg_user = update.effective_user
    return await _db(services.get_user_by_telegram_chat_id, tg_user.id)


def _semana_inicio(hoy: date) -> date:
    return hoy - timedelta(days=hoy.weekday())
