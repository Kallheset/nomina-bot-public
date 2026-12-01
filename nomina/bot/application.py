import asyncio
import logging
from typing import Any, Callable

from django.conf import settings
from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

from nomina.bot.observability import bind_telegram_context


_cached_application = None
logger = logging.getLogger(__name__)


def build_application(*, polling: bool = False):
    token = getattr(settings, "TELEGRAM_BOT_TOKEN", None)
    if not token:
        token = getattr(settings, "telegram_bot_token", None)

    from nomina.bot.persistence import DjangoTelegramPersistence

    application = (
        Application.builder()
        .token(token)
        .connect_timeout(30)
        .read_timeout(30)
        .persistence(DjangoTelegramPersistence())
        .build()
    )

    from nomina.bot.conversations import build_entry_conversation_handler
    from nomina.bot.handlers import (
        anticipo_proyeccion_handler,
        ayuda_handler,
        borrar_handler,
        cobro_handler,
        dia_handler,
        distanciasem_handler,
        editar_handler,
        hoy_handler,
        mes_handler,
        nomina_handler,
        objetivos_handler,
        pagofinal_handler,
        periodo_handler,
        ranking_handler,
        registros_handler,
        reject_unlinked_handler,
        reto_handler,
        screenshot_confirm_handler,
        screenshot_handler,
        semana_handler,
        smart_paste_handler,
        start_handler,
        verificar_handler,
    )
    from nomina.bot.handlers import GROUP_ALBUM_SCREENSHOTS_KEY

    # Album photos can only be merged into one preview where a single process
    # handles them concurrently (polling); see handlers._screenshot_read_group.
    application.bot_data[GROUP_ALBUM_SCREENSHOTS_KEY] = polling

    screenshot_filter = filters.PHOTO | filters.Document.IMAGE
    unlinked_guard_filter = (
        filters.TEXT & ~filters.Regex(r"^/start\b")
    ) | screenshot_filter
    application.add_handler(
        MessageHandler(unlinked_guard_filter, reject_unlinked_handler), group=-1
    )
    application.add_handler(build_entry_conversation_handler())
    application.add_handler(CommandHandler("start", start_handler))
    application.add_handler(CommandHandler("dia", dia_handler))
    application.add_handler(CommandHandler("distanciasem", distanciasem_handler))
    application.add_handler(CommandHandler("objetivos", objetivos_handler))
    application.add_handler(CommandHandler("hoy", hoy_handler))
    application.add_handler(CommandHandler("semana", semana_handler))
    application.add_handler(CommandHandler("mes", mes_handler))
    application.add_handler(CommandHandler("registros", registros_handler))
    application.add_handler(CommandHandler("nomina", nomina_handler))
    application.add_handler(CommandHandler("anticipo", anticipo_proyeccion_handler))
    application.add_handler(CommandHandler("pagofinal", pagofinal_handler))
    application.add_handler(CommandHandler("verificar", verificar_handler))
    application.add_handler(CommandHandler("reto", reto_handler))
    application.add_handler(CommandHandler("ranking", ranking_handler))
    application.add_handler(CommandHandler("borrar", borrar_handler))
    application.add_handler(CommandHandler("editar", editar_handler))
    application.add_handler(CommandHandler("cobro", cobro_handler))
    application.add_handler(CommandHandler("periodo", periodo_handler))
    # Polling runs in one process: reading a screenshot takes about a minute, so it
    # must not block the Save/Cancel buttons of other previews. The Celery webhook
    # path keeps blocking so each task finishes its work before returning.
    application.add_handler(
        MessageHandler(screenshot_filter, screenshot_handler, block=not polling)
    )
    application.add_handler(
        CallbackQueryHandler(
            screenshot_confirm_handler, pattern=r"^screenshot:(save|cancel)(:[\w-]+)?$"
        )
    )
    application.add_handler(CommandHandler("ayuda", ayuda_handler))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, smart_paste_handler)
    )

    return application


async def _process_telegram_update_payload(
    payload: dict[str, Any], application_factory: Callable = build_application
) -> dict[str, Any]:
    global _cached_application

    if _cached_application is None:
        application = application_factory()
        await application.initialize()
        await application.start()
        _cached_application = application
    else:
        application = _cached_application

    await _refresh_persistence(application)
    update = Update.de_json(payload, application.bot)
    with bind_telegram_context(update):
        await application.process_update(update)
    if hasattr(application, "update_persistence"):
        await _update_persistence_or_raise(application)

    return {"update_id": payload.get("update_id"), "status": "processed"}


async def _update_persistence_or_raise(application: Application) -> None:
    persistence_errors: list[Exception] = []

    async def capture_persistence_error(update: object, context: object) -> None:
        error = getattr(context, "error", None)
        if isinstance(error, Exception):
            persistence_errors.append(error)

    application.add_error_handler(capture_persistence_error, block=True)
    try:
        await application.update_persistence()
    except Exception:
        logger.exception("Telegram persistence update failed")
        raise
    finally:
        application.remove_error_handler(capture_persistence_error)

    if persistence_errors:
        error = persistence_errors[0]
        logger.error(
            "Telegram persistence update failed",
            exc_info=(type(error), error, error.__traceback__),
        )
        raise RuntimeError("Telegram persistence update failed") from error


async def _refresh_persistence(application: Application) -> None:
    persistence = getattr(application, "persistence", None)
    if persistence is None:
        return

    if persistence.store_data.user_data:
        application._user_data.clear()
        application._user_data.update(await persistence.get_user_data())

    for handlers in application.handlers.values():
        for handler in handlers:
            if isinstance(handler, ConversationHandler) and handler.persistent:
                await application._add_ch_to_persistence(handler)


def process_telegram_update_payload(
    payload: dict[str, Any], application_factory: Callable = build_application
) -> dict[str, Any]:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(
            _process_telegram_update_payload(payload, application_factory)
        )

    raise RuntimeError(
        "process_telegram_update_payload cannot run inside a running event loop"
    )
