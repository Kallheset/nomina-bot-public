from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from telegram import Update

from nomina.core import services
from nomina.core.llm_parser import (
    DailyRecordExtract,
    SmartPastePayload,
    SmartPasteValidationError,
)
from nomina.core.models import DailyRecord
from tests.bot.test_django_bot_handlers import (
    db_call,
    make_photo_update,
    make_update,
    profile_chat_id,
)

pytestmark = pytest.mark.django_db

PENDING_KEY = "pending_screenshots"


@pytest.fixture(autouse=True)
def vision_model(settings):
    settings.LLM_VISION_MODEL = "qwen2.5vl:7b"


def _screenshot_payload():
    return SmartPastePayload(
        daily_records=[
            DailyRecordExtract(
                date=date(2026, 11, 29),
                total_pedidos=26,
                agrupados=Decimal("5"),
                propinas=Decimal("3.07"),
            ),
            DailyRecordExtract(
                date=date(2026, 11, 28),
                total_pedidos=21,
                agrupados=Decimal("3"),
                propinas=Decimal("6.47"),
            ),
        ],
        confidence="high",
    )


def _with_downloadable_photo(
    update,
    *,
    file_size=150_000,
    data=b"jpeg-bytes",
    message_id=1,
    media_group_id=None,
):
    update.message.message_id = message_id
    update.message.media_group_id = media_group_id
    photo = update.message.photo[-1]
    photo.file_size = file_size
    tg_file = MagicMock()
    tg_file.download_as_bytearray = AsyncMock(return_value=bytearray(data))
    photo.get_file = AsyncMock(return_value=tg_file)
    update.message.document = None
    processing = MagicMock()
    processing.edit_text = AsyncMock()
    update.message.reply_text.return_value = processing
    return processing


async def _records(user):
    return await db_call(
        lambda: list(
            DailyRecord.objects.filter(user=user)
            .order_by("fecha")
            .values_list("fecha", "total_pedidos", "agrupados", "propinas")
        )
    )


async def test_screenshot_handler_shows_preview_and_saves_nothing_yet(user_factory):
    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_preview", telegram_id=811_001)
    update, context = make_photo_update(
        file_ids=("small", "large"), user_id=await profile_chat_id(user)
    )
    processing = _with_downloadable_photo(update)

    with patch(
        "nomina.bot.handlers.llm_parser.parse_metrics_screenshot",
        return_value=_screenshot_payload(),
    ) as parse:
        await screenshot_handler(update, context)

    update.message.photo[-1].get_file.assert_awaited_once()
    args, kwargs = parse.call_args
    assert args == (b"jpeg-bytes", "image/jpeg")
    assert isinstance(kwargs["today"], date)
    assert await _records(user) == []
    assert [
        d["date"] for d in context.user_data[PENDING_KEY]["m1"]["daily_records"]
    ] == [
        "2026-11-28",
        "2026-11-29",
    ]
    text = processing.edit_text.call_args.args[0]
    assert "29/11/2026" in text
    assert "26 pedidos" in text
    assert "3.07 €" in text
    assert "¿Lo guardo?" in text
    markup = processing.edit_text.call_args.kwargs["reply_markup"]
    buttons = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert buttons == ["screenshot:save:m1", "screenshot:cancel:m1"]


async def test_screenshot_preview_shows_previous_values_for_days_already_loaded(
    user_factory,
):
    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_existing", telegram_id=811_010)
    await db_call(
        services.create_or_update,
        user.id,
        date(2026, 11, 29),
        services.DiaInput(
            total_pedidos=24, agrupados=Decimal("5"), propinas=Decimal("1.50")
        ),
    )
    update, context = make_photo_update(
        file_ids=("small", "large"), user_id=await profile_chat_id(user)
    )
    processing = _with_downloadable_photo(update)

    with patch(
        "nomina.bot.handlers.llm_parser.parse_metrics_screenshot",
        return_value=_screenshot_payload(),
    ):
        await screenshot_handler(update, context)

    lines = processing.edit_text.call_args.args[0].splitlines()
    assert "• 28/11/2026 (nuevo): 21 pedidos · 3 agrupados · 6.47 € propinas" in lines
    assert (
        "• 29/11/2026 (ya cargado): 26 pedidos (antes 24) · 5 agrupados · "
        "3.07 € propinas (antes 1.50 €)"
    ) in lines
    assert "Los días ya cargados se reemplazan con estos valores." in lines
    # Preview only: the stored day keeps its old values until the user confirms.
    assert (date(2026, 11, 29), 24, Decimal("5"), Decimal("1.50")) in await _records(
        user
    )


def test_screenshot_preview_marks_loaded_days_without_changes():
    from nomina.bot.messages import msg_screenshot_preview

    payload = _screenshot_payload()
    existing = {
        date(2026, 11, 29): MagicMock(
            total_pedidos=26, agrupados=Decimal("5.0"), propinas=Decimal("3.07")
        )
    }

    lines = msg_screenshot_preview(payload, existing).splitlines()

    assert (
        "• 29/11/2026 (ya cargado, sin cambios): 26 pedidos · 5 agrupados · "
        "3.07 € propinas"
    ) in lines


def test_screenshot_preview_without_loaded_days_skips_the_replace_notice():
    from nomina.bot.messages import msg_screenshot_preview

    text = msg_screenshot_preview(_screenshot_payload(), {})

    assert "(nuevo)" in text
    assert "reemplazan" not in text
    assert text.endswith("¿Lo guardo?")


async def test_screenshot_confirm_save_persists_the_pending_days(user_factory):
    from nomina.bot.handlers import screenshot_confirm_handler

    user = await db_call(user_factory, "screenshot_save", telegram_id=811_002)
    update, context = make_update(
        user_id=await profile_chat_id(user), callback_data="screenshot:save:m1"
    )
    context.user_data[PENDING_KEY] = {
        "m1": _screenshot_payload().model_dump(mode="json")
    }

    await screenshot_confirm_handler(update, context)

    assert await _records(user) == [
        (date(2026, 11, 28), 21, Decimal("3"), Decimal("6.47")),
        (date(2026, 11, 29), 26, Decimal("5"), Decimal("3.07")),
    ]
    assert "m1" not in context.user_data[PENDING_KEY]
    update.callback_query.answer.assert_awaited_once()
    assert "Guardé 2 días" in update.callback_query.edit_message_text.call_args.args[0]


async def test_screenshot_confirm_cancel_discards_without_saving(user_factory):
    from nomina.bot.handlers import screenshot_confirm_handler

    user = await db_call(user_factory, "screenshot_cancel", telegram_id=811_003)
    update, context = make_update(
        user_id=await profile_chat_id(user), callback_data="screenshot:cancel:m1"
    )
    context.user_data[PENDING_KEY] = {
        "m1": _screenshot_payload().model_dump(mode="json")
    }

    await screenshot_confirm_handler(update, context)

    assert await _records(user) == []
    assert "m1" not in context.user_data[PENDING_KEY]
    assert "Descarté" in update.callback_query.edit_message_text.call_args.args[0]


async def test_screenshot_confirm_without_pending_capture_saves_nothing(user_factory):
    from nomina.bot.handlers import screenshot_confirm_handler

    user = await db_call(user_factory, "screenshot_stale", telegram_id=811_004)
    update, context = make_update(
        user_id=await profile_chat_id(user), callback_data="screenshot:save:m1"
    )

    await screenshot_confirm_handler(update, context)

    assert await _records(user) == []
    assert "expiró" in update.callback_query.edit_message_text.call_args.args[0]


async def test_screenshot_confirm_reports_locked_period_and_keeps_nothing(
    user_factory,
):
    from nomina.bot.handlers import screenshot_confirm_handler

    user = await db_call(user_factory, "screenshot_locked", telegram_id=811_005)
    await db_call(
        services.close_payroll_period, user.id, date(2026, 11, 23), date(2026, 11, 29)
    )
    update, context = make_update(
        user_id=await profile_chat_id(user), callback_data="screenshot:save:m1"
    )
    context.user_data[PENDING_KEY] = {
        "m1": _screenshot_payload().model_dump(mode="json")
    }

    await screenshot_confirm_handler(update, context)

    assert await _records(user) == []
    assert (
        "No pude guardar" in update.callback_query.edit_message_text.call_args.args[0]
    )


async def test_screenshot_confirm_rejects_unlinked_users():
    from nomina.bot.handlers import screenshot_confirm_handler

    update, context = make_update(user_id=811_099, callback_data="screenshot:save:m1")
    context.user_data[PENDING_KEY] = {
        "m1": _screenshot_payload().model_dump(mode="json")
    }
    before = await db_call(DailyRecord.objects.count)

    await screenshot_confirm_handler(update, context)

    assert "vincul" in update.callback_query.edit_message_text.call_args.args[0]
    assert await db_call(DailyRecord.objects.count) == before


async def test_screenshot_handler_reports_unreadable_capture(user_factory):
    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_unreadable", telegram_id=811_006)
    update, context = make_photo_update(user_id=await profile_chat_id(user))
    processing = _with_downloadable_photo(update)

    with patch(
        "nomina.bot.handlers.llm_parser.parse_metrics_screenshot",
        side_effect=SmartPasteValidationError("LLM returned low confidence"),
    ):
        await screenshot_handler(update, context)

    assert PENDING_KEY not in context.user_data
    assert "No pude leer la captura" in processing.edit_text.call_args.args[0]


async def test_screenshot_handler_rejects_oversized_files_before_download(
    user_factory,
):
    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_big", telegram_id=811_007)
    update, context = make_photo_update(user_id=await profile_chat_id(user))
    _with_downloadable_photo(update, file_size=11 * 1024 * 1024)

    with patch("nomina.bot.handlers.llm_parser.parse_metrics_screenshot") as parse:
        await screenshot_handler(update, context)

    update.message.photo[-1].get_file.assert_not_awaited()
    parse.assert_not_called()
    assert "demasiado grande" in update.message.reply_text.call_args.args[0]


async def test_screenshot_handler_explains_when_vision_is_not_configured(
    settings, user_factory
):
    from nomina.bot.handlers import screenshot_handler

    settings.LLM_VISION_MODEL = ""
    user = await db_call(user_factory, "screenshot_off", telegram_id=811_008)
    update, context = make_photo_update(user_id=await profile_chat_id(user))
    _with_downloadable_photo(update)

    with patch("nomina.bot.handlers.llm_parser.parse_metrics_screenshot") as parse:
        await screenshot_handler(update, context)

    parse.assert_not_called()
    assert "no está configurada" in update.message.reply_text.call_args.args[0]


def _raw_update(application, message):
    base = {
        "message_id": 20,
        "date": 1,
        "chat": {"id": 1, "type": "private"},
        "from": {"id": 1, "is_bot": False, "first_name": "Tester"},
    }
    return Update.de_json(
        {"update_id": 300, "message": base | message}, application.bot
    )


def test_application_routes_photos_through_guard_and_screenshot_handler(settings):
    from telegram.ext import CallbackQueryHandler

    from nomina.bot.application import build_application
    from nomina.bot.handlers import (
        reject_unlinked_handler,
        screenshot_confirm_handler,
        screenshot_handler,
    )

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"
    application = build_application()
    photo_update = _raw_update(
        application,
        {"photo": [{"file_id": "f", "file_unique_id": "u", "width": 1, "height": 1}]},
    )
    image_document_update = _raw_update(
        application,
        {
            "document": {
                "file_id": "d",
                "file_unique_id": "du",
                "mime_type": "image/png",
            }
        },
    )

    guard = application.handlers[-1][0]
    assert guard.callback is reject_unlinked_handler
    assert guard.check_update(photo_update)
    assert guard.check_update(image_document_update)

    main = application.handlers[0]
    photo_handler = next(
        h for h in main if getattr(h, "callback", None) is screenshot_handler
    )
    assert photo_handler.check_update(photo_update)
    assert photo_handler.check_update(image_document_update)
    confirm = next(h for h in main if isinstance(h, CallbackQueryHandler))
    assert confirm.callback is screenshot_confirm_handler
    assert confirm.pattern.match("screenshot:save:123456")
    assert confirm.pattern.match("screenshot:cancel:m42")
    assert confirm.pattern.match("screenshot:save")


def _extract(day, pedidos):
    return DailyRecordExtract(
        date=date(2026, 11, day),
        total_pedidos=pedidos,
        agrupados=Decimal("2"),
        propinas=Decimal("1.00"),
    )


async def test_album_screenshots_produce_one_preview_with_every_day(user_factory):
    import asyncio
    import threading

    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_album", telegram_id=811_020)
    chat_id = await profile_chat_id(user)
    first, context = make_photo_update(user_id=chat_id)
    context.bot_data["group_album_screenshots"] = True
    second, _ = make_photo_update(user_id=chat_id)
    second.message.reply_text = AsyncMock()
    processing = _with_downloadable_photo(
        first, message_id=10, media_group_id="album-1", data=b"week-1"
    )
    _with_downloadable_photo(
        second, message_id=11, media_group_id="album-1", data=b"week-2"
    )
    payloads = {
        b"week-1": SmartPastePayload(
            daily_records=[_extract(16, 20), _extract(17, 18)], confidence="high"
        ),
        b"week-2": SmartPastePayload(
            daily_records=[_extract(18, 22)], confidence="medium"
        ),
    }
    # Both reads must be in flight at once, as when Telegram delivers an album.
    both_reading = threading.Barrier(2, timeout=10)

    def parse(image, mime_type, *, today):
        both_reading.wait()
        return payloads[image]

    with patch(
        "nomina.bot.handlers.llm_parser.parse_metrics_screenshot", side_effect=parse
    ):
        await asyncio.gather(
            screenshot_handler(first, context), screenshot_handler(second, context)
        )

    second.message.reply_text.assert_not_awaited()
    pending = context.user_data[PENDING_KEY]["m10"]
    assert [d["date"] for d in pending["daily_records"]] == [
        "2026-11-16",
        "2026-11-17",
        "2026-11-18",
    ]
    assert pending["confidence"] == "medium"
    final = processing.edit_text.call_args
    assert "16/11/2026" in final.args[0] and "18/11/2026" in final.args[0]
    buttons = [
        b.callback_data
        for row in final.kwargs["reply_markup"].inline_keyboard
        for b in row
    ]
    assert buttons == ["screenshot:save:m10", "screenshot:cancel:m10"]
    assert await _records(user) == []


async def test_late_album_photo_gets_its_own_preview_without_replacing_the_first(
    user_factory,
):
    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_album_late", telegram_id=811_024)
    chat_id = await profile_chat_id(user)
    first, context = make_photo_update(user_id=chat_id)
    context.bot_data["group_album_screenshots"] = True
    late, _ = make_photo_update(user_id=chat_id)
    first_status = _with_downloadable_photo(
        first, message_id=40, media_group_id="album-5", data=b"early"
    )
    late_status = _with_downloadable_photo(
        late, message_id=41, media_group_id="album-5", data=b"late"
    )
    payloads = {
        b"early": SmartPastePayload(
            daily_records=[_extract(16, 20)], confidence="high"
        ),
        b"late": SmartPastePayload(daily_records=[_extract(17, 18)], confidence="high"),
    }

    # The late photo arrives after the first preview was already built.
    with patch(
        "nomina.bot.handlers.llm_parser.parse_metrics_screenshot",
        side_effect=lambda image, mime_type, *, today: payloads[image],
    ):
        await screenshot_handler(first, context)
        await screenshot_handler(late, context)

    pending = context.user_data[PENDING_KEY]
    assert [d["date"] for d in pending["m40"]["daily_records"]] == ["2026-11-16"]
    assert [d["date"] for d in pending["m41"]["daily_records"]] == ["2026-11-17"]
    for status, capture_id in ((first_status, "m40"), (late_status, "m41")):
        markup = status.edit_text.call_args.kwargs["reply_markup"]
        assert markup.inline_keyboard[0][0].callback_data == (
            f"screenshot:save:{capture_id}"
        )


async def test_album_preview_warns_about_screenshots_that_could_not_be_read(
    user_factory,
):
    import asyncio
    import threading

    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_album_bad", telegram_id=811_021)
    chat_id = await profile_chat_id(user)
    first, context = make_photo_update(user_id=chat_id)
    context.bot_data["group_album_screenshots"] = True
    second, _ = make_photo_update(user_id=chat_id)
    processing = _with_downloadable_photo(
        first, message_id=20, media_group_id="album-2", data=b"good"
    )
    _with_downloadable_photo(
        second, message_id=21, media_group_id="album-2", data=b"blurry"
    )
    both_reading = threading.Barrier(2, timeout=10)

    def parse(image, mime_type, *, today):
        both_reading.wait()
        if image == b"blurry":
            raise SmartPasteValidationError("LLM returned low confidence")
        return SmartPastePayload(daily_records=[_extract(16, 20)], confidence="high")

    with patch(
        "nomina.bot.handlers.llm_parser.parse_metrics_screenshot", side_effect=parse
    ):
        await asyncio.gather(
            screenshot_handler(first, context), screenshot_handler(second, context)
        )

    text = processing.edit_text.call_args.args[0]
    assert "1 captura no se pudo leer" in text
    assert "16/11/2026" in text
    assert list(context.user_data[PENDING_KEY]) == ["m20"]


async def test_screenshot_confirm_saves_only_its_own_capture(user_factory):
    from nomina.bot.handlers import screenshot_confirm_handler

    user = await db_call(user_factory, "screenshot_own", telegram_id=811_022)
    update, context = make_update(
        user_id=await profile_chat_id(user), callback_data="screenshot:save:m5"
    )
    other = SmartPastePayload(daily_records=[_extract(10, 30)], confidence="high")
    context.user_data[PENDING_KEY] = {
        "m5": _screenshot_payload().model_dump(mode="json"),
        "m6": other.model_dump(mode="json"),
    }

    await screenshot_confirm_handler(update, context)

    assert [row[0] for row in await _records(user)] == [
        date(2026, 11, 28),
        date(2026, 11, 29),
    ]
    assert list(context.user_data[PENDING_KEY]) == ["m6"]


async def test_screenshot_confirm_from_old_button_without_id_saves_nothing(
    user_factory,
):
    from nomina.bot.handlers import screenshot_confirm_handler

    user = await db_call(user_factory, "screenshot_legacy", telegram_id=811_023)
    update, context = make_update(
        user_id=await profile_chat_id(user), callback_data="screenshot:save"
    )
    context.user_data[PENDING_KEY] = {
        "m1": _screenshot_payload().model_dump(mode="json")
    }

    await screenshot_confirm_handler(update, context)

    assert await _records(user) == []
    assert "expiró" in update.callback_query.edit_message_text.call_args.args[0]
    assert list(context.user_data[PENDING_KEY]) == ["m1"]


@pytest.mark.parametrize(("polling", "blocking"), [(True, False), (False, True)])
def test_screenshot_reading_does_not_block_buttons_when_polling(
    settings, polling, blocking
):
    from nomina.bot.application import build_application
    from nomina.bot.handlers import screenshot_handler

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"
    application = build_application(polling=polling)

    assert application.bot_data.get("group_album_screenshots", False) is polling

    handler = next(
        h
        for h in application.handlers[0]
        if getattr(h, "callback", None) is screenshot_handler
    )
    # In polling mode the minute-long read must not hold the Save button queue;
    # the Celery webhook path keeps blocking so each task finishes its work.
    assert handler.block is blocking


async def test_screenshot_preview_is_persisted_immediately(user_factory):
    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_flush", telegram_id=811_030)
    chat_id = await profile_chat_id(user)
    update, context = make_photo_update(user_id=chat_id)
    _with_downloadable_photo(update)

    with patch(
        "nomina.bot.handlers.llm_parser.parse_metrics_screenshot",
        return_value=_screenshot_payload(),
    ):
        await screenshot_handler(update, context)

    # Each update reloads user_data from the DB and polling only flushes every
    # minute, so an unflushed preview would "expire" on the next message.
    context.application.mark_data_for_update_persistence.assert_called_with(
        user_ids=chat_id
    )
    context.application.update_persistence.assert_awaited()


async def test_screenshot_confirm_persists_the_removed_capture(user_factory):
    from nomina.bot.handlers import screenshot_confirm_handler

    user = await db_call(user_factory, "screenshot_flush_ok", telegram_id=811_031)
    chat_id = await profile_chat_id(user)
    update, context = make_update(user_id=chat_id, callback_data="screenshot:cancel:m1")
    context.user_data[PENDING_KEY] = {
        "m1": _screenshot_payload().model_dump(mode="json")
    }

    await screenshot_confirm_handler(update, context)

    context.application.mark_data_for_update_persistence.assert_called_with(
        user_ids=chat_id
    )
    context.application.update_persistence.assert_awaited()


async def test_webhook_mode_gives_each_album_photo_its_own_preview(user_factory):
    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_webhook", telegram_id=811_032)
    chat_id = await profile_chat_id(user)
    first, context = make_photo_update(user_id=chat_id)
    second, _ = make_photo_update(user_id=chat_id)
    first_status = _with_downloadable_photo(
        first, message_id=30, media_group_id="album-3", data=b"a"
    )
    second_status = _with_downloadable_photo(
        second, message_id=31, media_group_id="album-3", data=b"b"
    )
    payloads = {
        b"a": SmartPastePayload(daily_records=[_extract(16, 20)], confidence="high"),
        b"b": SmartPastePayload(daily_records=[_extract(17, 18)], confidence="high"),
    }

    with patch(
        "nomina.bot.handlers.llm_parser.parse_metrics_screenshot",
        side_effect=lambda image, mime_type, *, today: payloads[image],
    ):
        await screenshot_handler(first, context)
        await screenshot_handler(second, context)

    pending = context.user_data[PENDING_KEY]
    assert [d["date"] for d in pending["m30"]["daily_records"]] == ["2026-11-16"]
    assert [d["date"] for d in pending["m31"]["daily_records"]] == ["2026-11-17"]
    for status, capture_id in ((first_status, "m30"), (second_status, "m31")):
        markup = status.edit_text.call_args.kwargs["reply_markup"]
        assert markup.inline_keyboard[0][0].callback_data == (
            f"screenshot:save:{capture_id}"
        )


async def test_screenshot_reports_failure_when_the_preview_cannot_be_built(
    user_factory,
):
    from nomina.bot.handlers import screenshot_handler

    user = await db_call(user_factory, "screenshot_preview_err", telegram_id=811_033)
    update, context = make_photo_update(user_id=await profile_chat_id(user))
    processing = _with_downloadable_photo(update)

    with (
        patch(
            "nomina.bot.handlers.llm_parser.parse_metrics_screenshot",
            return_value=_screenshot_payload(),
        ),
        patch(
            "nomina.bot.handlers.services.get_periodo",
            side_effect=RuntimeError("db down"),
        ),
    ):
        await screenshot_handler(update, context)

    assert "Falló la lectura" in processing.edit_text.call_args.args[0]
    assert PENDING_KEY not in context.user_data


async def test_failed_status_message_does_not_leave_a_read_in_progress(user_factory):
    from nomina.bot import handlers

    user = await db_call(user_factory, "screenshot_status_err", telegram_id=811_034)
    update, context = make_photo_update(user_id=await profile_chat_id(user))
    _with_downloadable_photo(update, media_group_id="album-4")
    context.bot_data["group_album_screenshots"] = True
    update.message.reply_text.side_effect = RuntimeError("telegram down")

    with pytest.raises(RuntimeError):
        await handlers.screenshot_handler(update, context)

    assert not any(key.endswith(":album-4") for key in handlers._screenshot_reads)
