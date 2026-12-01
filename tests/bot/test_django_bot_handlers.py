from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from asgiref.sync import sync_to_async
from telegram import CallbackQuery, Message, PhotoSize, Update, User
from telegram.ext import ConversationHandler, MessageHandler

from nomina.core import services
from nomina.core.models import DailyRecord, NominaRecord, TelegramProfile


pytestmark = pytest.mark.django_db

_TG_ID = 999_700
_REAL_DATE = date


async def db_call(func, *args, **kwargs):
    return await sync_to_async(func, thread_sensitive=True)(*args, **kwargs)


def make_context(args=None):
    context = MagicMock()
    context.args = args or []
    context.user_data = {}
    context.chat_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.application.update_persistence = AsyncMock()
    return context


def make_update(
    args=None,
    user_id=_TG_ID,
    username="django_bot_user",
    text=None,
    photos=None,
    callback_data=None,
):
    if args is None and text:
        parts = text.split()
        args = parts[1:] if parts and parts[0].startswith("/") else parts

    user = MagicMock(spec=User)
    user.id = user_id
    user.username = username

    message = MagicMock(spec=Message)
    message.reply_text = AsyncMock()
    message.text = text or (" ".join(args or []))
    message.photo = photos or []

    callback_query = None
    if callback_data is not None:
        callback_query = MagicMock(spec=CallbackQuery)
        callback_query.data = callback_data
        callback_query.from_user = user
        callback_query.answer = AsyncMock()
        callback_query.edit_message_text = AsyncMock()

    update = MagicMock(spec=Update)
    update.effective_user = user
    update.message = message
    update.effective_message = message
    update.callback_query = callback_query

    context = make_context(args=args)

    return update, context


def make_photo_update(*, file_ids=("receipt-large",), **kwargs):
    photos = []
    for index, file_id in enumerate(file_ids):
        photo = MagicMock(spec=PhotoSize)
        photo.file_id = file_id
        photo.file_unique_id = f"unique-{index}"
        photo.width = 100 + index
        photo.height = 100 + index
        photos.append(photo)
    return make_update(photos=photos, **kwargs)


def make_date_mock(today: date):
    mock_date = MagicMock(wraps=_REAL_DATE)
    mock_date.today.return_value = today
    mock_date.fromisoformat = _REAL_DATE.fromisoformat
    mock_date.side_effect = lambda *args, **kwargs: _REAL_DATE(*args, **kwargs)
    return mock_date


def fake_record(
    fecha,
    total_pedidos=20,
    agrupados=Decimal("4"),
    propinas=Decimal("0"),
    dist_t1=0,
    dist_t2=0,
    dist_t3=0,
):
    simples = Decimal(total_pedidos) - (Decimal("2") * Decimal(agrupados))
    return SimpleNamespace(
        fecha=fecha,
        total_pedidos=total_pedidos,
        simples=simples,
        agrupados=Decimal(agrupados),
        propinas=Decimal(propinas),
        dist_t1=dist_t1,
        dist_t2=dist_t2,
        dist_t3=dist_t3,
        dist_bonus=Decimal("0"),
    )


def fake_user(user_id=1, telegram_id=_TG_ID, username="django_bot_user"):
    return SimpleNamespace(
        id=user_id,
        username=username,
        telegram_profile=SimpleNamespace(telegram_chat_id=telegram_id),
    )


async def profile_chat_id(user):
    return await db_call(
        lambda: TelegramProfile.objects.get(user=user).telegram_chat_id
    )


async def test_django_start_and_help_handlers_reply_with_bot_commands():
    from nomina.bot.handlers import ayuda_handler, start_handler

    start_update, start_context = make_update()
    await start_handler(start_update, start_context)

    help_update, help_context = make_update()
    await ayuda_handler(help_update, help_context)

    assert "bot" in start_update.message.reply_text.call_args[0][0].lower()
    assert "/dia" in help_update.message.reply_text.call_args[0][0]


async def test_django_start_handler_links_valid_deep_link_to_profile(user_factory):
    from nomina.bot.handlers import start_handler

    user = await db_call(user_factory, "linkable_driver")
    link_uuid = uuid4()
    await db_call(
        lambda: TelegramProfile.objects.filter(user=user).update(
            link_uuid=link_uuid,
            telegram_chat_id=None,
            telegram_username="old_name",
        )
    )
    update, context = make_update(
        text=f"/start {link_uuid}", user_id=_TG_ID + 90, username="linked_driver"
    )

    await start_handler(update, context)

    profile = await db_call(lambda: TelegramProfile.objects.get(user=user))
    assert profile.telegram_chat_id == _TG_ID + 90
    assert profile.telegram_username == "linked_driver"
    assert profile.link_uuid is None
    assert "vinculada" in update.message.reply_text.call_args[0][0]


async def test_django_start_handler_rejects_invalid_or_expired_deep_link():
    from nomina.bot.handlers import start_handler

    update, context = make_update(text=f"/start {uuid4()}", user_id=_TG_ID + 91)

    await start_handler(update, context)

    assert "inválido" in update.message.reply_text.call_args[0][0].lower()


async def test_django_dia_handler_rejects_daily_record_writes_through_legacy_command():
    from nomina.bot.handlers import dia_handler

    target_date = _REAL_DATE(2099, 5, 6)
    update, context = make_update(args=[target_date.isoformat(), "20", "4", "8.50"])

    await dia_handler(update, context)

    user = await db_call(services.get_or_create_user, _TG_ID, "django_bot_user")
    record = await db_call(services.get_by_fecha, user.id, target_date)

    assert record is None
    assert "/cargar" in update.message.reply_text.call_args[0][0]


@pytest.mark.parametrize(
    ("command_text", "expected_reply"),
    [
        ("/dia", "/cargar"),
        ("/dia 10 not-a-decimal", "/cargar"),
        ("/dia 2026-05-05 20 4 2.50 9", "/cargar"),
    ],
)
async def test_django_dia_handler_rejects_invalid_daily_entry_inputs(
    command_text, expected_reply
):
    from nomina.bot.handlers import dia_handler

    update, context = make_update(text=command_text, user_id=_TG_ID + 11)

    await dia_handler(update, context)

    reply = update.message.reply_text.call_args[0][0]
    records = await db_call(
        lambda: list(
            DailyRecord.objects.filter(
                user__telegram_profile__telegram_chat_id=_TG_ID + 11
            )
        )
    )
    assert expected_reply in reply
    assert records == []


async def test_django_distanciasem_handler_writes_weekly_distance():
    from nomina.bot.handlers import distanciasem_handler

    user = await db_call(services.get_or_create_user, _TG_ID, "django_bot_user")
    monday = _REAL_DATE(2099, 10, 14)
    await db_call(
        services.create_or_update,
        user.id,
        monday,
        services.DiaInput(total_pedidos=25, agrupados=Decimal("5")),
    )
    await db_call(
        services.create_or_update,
        user.id,
        monday + timedelta(days=1),
        services.DiaInput(total_pedidos=20, agrupados=Decimal("4")),
    )

    update, context = make_update(args=[monday.isoformat(), "18", "17", "3"])
    await distanciasem_handler(update, context)

    records = await db_call(services.get_semana, user.id, monday)
    assert [(record.dist_t1, record.dist_t2, record.dist_t3) for record in records] == [
        (0, 0, 0),
        (18, 17, 3),
    ]
    assert (
        "Acumulado semanal de distancia guardado"
        in update.message.reply_text.call_args[0][0]
    )


async def test_django_verificar_handler_persists_nomina_record():
    from nomina.bot.handlers import verificar_handler

    user = await db_call(services.get_or_create_user, _TG_ID + 1, "django_nomina_user")
    await db_call(
        services.create_or_update,
        user.id,
        _REAL_DATE(2098, 4, 15),
        services.DiaInput(
            total_pedidos=20,
            agrupados=Decimal("4"),
            propinas=Decimal("3.50"),
            dist_t1=2,
            dist_t2=1,
        ),
    )
    update, context = make_update(
        args=["284", "90", "2284.81"],
        user_id=await profile_chat_id(user),
        username=user.username,
    )

    with patch("nomina.bot.handlers.date", new=make_date_mock(_REAL_DATE(2098, 4, 30))):
        await verificar_handler(update, context)

    records = await db_call(lambda: list(NominaRecord.objects.filter(user_id=user.id)))
    assert len(records) == 1
    assert records[0].tipo == "verificacion"
    assert records[0].bruto == Decimal("2284.81")
    assert "Verificación" in update.message.reply_text.call_args[0][0]


async def test_django_verificar_handler_marks_matching_receipt_as_ok_from_photo_update():
    from nomina.bot.handlers import verificar_handler

    user = await db_call(
        services.get_or_create_user, _TG_ID + 20, "django_matching_receipt_user"
    )
    payroll_day = _REAL_DATE(2099, 7, 9)
    await db_call(
        services.create_or_update,
        user.id,
        payroll_day,
        services.DiaInput(
            total_pedidos=20,
            agrupados=Decimal("4"),
            propinas=Decimal("3.50"),
        ),
    )
    update, context = make_photo_update(
        text="/verificar 12 4 45.78",
        user_id=await profile_chat_id(user),
        username=user.username,
    )

    with patch("nomina.bot.handlers.date", new=make_date_mock(payroll_day)):
        await verificar_handler(update, context)

    records = await db_call(lambda: list(NominaRecord.objects.filter(user_id=user.id)))
    reply = update.message.reply_text.call_args[0][0]
    assert records[0].estado == "ok"
    assert records[0].receipt_payload == {
        "simples": "12",
        "agrupados": "4",
        "bruto": "45.78",
    }
    assert update.message.photo[-1].file_id == "receipt-large"
    assert "Todo cuadra" in reply


async def test_django_verificar_handler_marks_mismatched_receipt_with_differences():
    from nomina.bot.handlers import verificar_handler

    user = await db_call(
        services.get_or_create_user, _TG_ID + 21, "django_mismatch_receipt_user"
    )
    payroll_day = _REAL_DATE(2099, 8, 10)
    await db_call(
        services.create_or_update,
        user.id,
        payroll_day,
        services.DiaInput(total_pedidos=20, agrupados=Decimal("4")),
    )
    update, context = make_update(
        text="/verificar 11 4 1.00",
        user_id=await profile_chat_id(user),
        username=user.username,
    )

    with patch("nomina.bot.handlers.date", new=make_date_mock(payroll_day)):
        await verificar_handler(update, context)

    records = await db_call(lambda: list(NominaRecord.objects.filter(user_id=user.id)))
    reply = update.message.reply_text.call_args[0][0]
    assert records[0].estado == "diferencias"
    assert {key: Decimal(value) for key, value in records[0].diff_payload.items()} == {
        "simples": Decimal("1"),
        "agrupados": Decimal("0"),
        "bruto": Decimal("41.28"),
    }
    assert "Hay diferencias" in reply


@pytest.mark.parametrize(
    ("command_text", "expected_reply"),
    [
        ("/verificar", "Uso: /verificar"),
        ("/verificar 12 4 not-a-decimal", "Parámetros inválidos"),
    ],
)
async def test_django_verificar_handler_rejects_missing_or_invalid_receipt_values(
    command_text, expected_reply
):
    from nomina.bot.handlers import verificar_handler

    update, context = make_update(text=command_text, user_id=_TG_ID + 22)

    await verificar_handler(update, context)

    records = await db_call(
        lambda: list(
            NominaRecord.objects.filter(
                user__telegram_profile__telegram_chat_id=_TG_ID + 22
            )
        )
    )
    assert expected_reply in update.message.reply_text.call_args[0][0]
    assert records == []


async def test_django_hoy_handler_reports_empty_and_registered_day():
    from nomina.bot.handlers import hoy_handler

    update_empty, context_empty = make_update()
    update_saved, context_saved = make_update()
    today = _REAL_DATE(2099, 9, 11)

    with (
        patch("nomina.bot.handlers.date", new=make_date_mock(today)),
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch(
            "nomina.bot.handlers._db",
            new=AsyncMock(side_effect=[None, fake_record(today)]),
        ),
    ):
        await hoy_handler(update_empty, context_empty)
        await hoy_handler(update_saved, context_saved)

    assert "No registraste nada hoy" in update_empty.message.reply_text.call_args[0][0]
    assert "Día guardado" in update_saved.message.reply_text.call_args[0][0]


async def test_django_hoy_handler_preserves_handlers_db_patch_seam():
    from nomina.bot.handlers import hoy_handler

    update, context = make_update()
    today = _REAL_DATE(2099, 9, 11)
    db = AsyncMock(side_effect=[fake_user(), None])

    with (
        patch("nomina.bot.handlers.date", new=make_date_mock(today)),
        patch("nomina.bot.handlers._db", new=db),
    ):
        await hoy_handler(update, context)

    assert db.await_count == 2
    assert "No registraste nada hoy" in update.message.reply_text.call_args[0][0]


async def test_django_summary_handlers_reply_for_week_month_and_payroll():
    from nomina.bot.handlers import mes_handler, nomina_handler, semana_handler

    today = _REAL_DATE(2099, 9, 12)
    records = [fake_record(today, propinas=Decimal("1.25"), dist_t1=2)]
    updates = [make_update()[0] for _ in range(3)]
    contexts = [make_context() for _ in range(3)]

    with (
        patch("nomina.bot.handlers.date", new=make_date_mock(today)),
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch(
            "nomina.bot.handlers._db",
            new=AsyncMock(
                side_effect=[
                    records,
                    None,
                    records,
                    Decimal("0"),
                    Decimal("0"),
                    records,
                    Decimal("0"),
                    Decimal("0"),
                    [],
                ]
            ),
        ),
    ):
        await semana_handler(updates[0], contexts[0])
        await mes_handler(updates[1], contexts[1])
        await nomina_handler(updates[2], contexts[2])

    assert "Semana" in updates[0].message.reply_text.call_args[0][0]
    assert "Proyección nómina" in updates[1].message.reply_text.call_args[0][0]
    assert "Neto estimado" in updates[2].message.reply_text.call_args[0][0]


@pytest.mark.parametrize(
    ("handler_name", "command_text", "expected_reply"),
    [
        ("mes_handler", "/mes", "Sin registros este mes"),
        ("nomina_handler", "/nomina", "Sin registros este mes"),
    ],
)
async def test_django_monthly_handlers_report_empty_month(
    handler_name, command_text, expected_reply
):
    import nomina.bot.handlers as handlers

    update, context = make_update(text=command_text)

    with (
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch("nomina.bot.handlers._db", new=AsyncMock(return_value=[])),
    ):
        await getattr(handlers, handler_name)(update, context)

    assert expected_reply in update.message.reply_text.call_args[0][0]


async def test_django_reto_ranking_objetivos_and_cobro_handlers_accept_valid_commands():
    from nomina.bot.handlers import (
        cobro_handler,
        objetivos_handler,
        ranking_handler,
        reto_handler,
    )

    today = _REAL_DATE(2099, 9, 13)
    updates = [
        make_update(text="/reto 250 50")[0],
        make_update(text="/ranking 1")[0],
        make_update(text="/objetivos 250 225 200 50 30 15")[0],
        make_update(text="/cobro 120.50 2099-09-01 2099-09-15")[0],
    ]
    contexts = [
        make_context(["250", "50"]),
        make_context(["1"]),
        make_context(["250", "225", "200", "50", "30", "15"]),
        make_context(["120.50", "2099-09-01", "2099-09-15"]),
    ]
    anticipo = SimpleNamespace(
        importe=Decimal("120.50"),
        fecha_cobro=today,
        periodo_inicio=_REAL_DATE(2099, 9, 1),
        periodo_fin=_REAL_DATE(2099, 9, 15),
    )

    with (
        patch("nomina.bot.handlers.date", new=make_date_mock(today)),
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch("nomina.bot.handlers._pedidos_semana", new=AsyncMock(return_value=252)),
        patch(
            "nomina.bot.handlers._db",
            new=AsyncMock(side_effect=[None, None, None, anticipo, [anticipo]]),
        ),
    ):
        await reto_handler(updates[0], contexts[0])
        await ranking_handler(updates[1], contexts[1])
        await objetivos_handler(updates[2], contexts[2])
        await cobro_handler(updates[3], contexts[3])

    assert "Reto semanal guardado" in updates[0].message.reply_text.call_args[0][0]
    assert "Ranking del mes guardado" in updates[1].message.reply_text.call_args[0][0]
    assert "Objetivos de la semana" in updates[2].message.reply_text.call_args[0][0]
    assert "Anticipo registrado" in updates[3].message.reply_text.call_args[0][0]


@pytest.mark.parametrize(
    ("handler_name", "command_text", "expected_reply"),
    [
        ("reto_handler", "/reto", "Uso: /reto"),
        ("reto_handler", "/reto one 50", "Parámetros inválidos"),
        ("ranking_handler", "/ranking", "Uso: /ranking"),
        ("ranking_handler", "/ranking 4", "El puesto debe ser 1, 2 o 3"),
        ("objetivos_handler", "/objetivos", "Uso: /objetivos"),
        (
            "objetivos_handler",
            "/objetivos 200 225 250 50 30 15",
            "Parámetros inválidos",
        ),
        ("cobro_handler", "/cobro", "Uso: /cobro"),
        ("cobro_handler", "/cobro -1", "Importe inválido"),
    ],
)
async def test_django_simple_command_handlers_reject_invalid_inputs(
    handler_name, command_text, expected_reply
):
    import nomina.bot.handlers as handlers

    update, context = make_update(text=command_text)

    await getattr(handlers, handler_name)(update, context)

    assert expected_reply in update.message.reply_text.call_args[0][0]


async def test_django_periodo_and_registros_handlers_reply_with_records():
    from nomina.bot.handlers import periodo_handler, registros_handler

    today = _REAL_DATE(2099, 10, 14)
    records = [fake_record(today, propinas=Decimal("2"))]
    periodo_update, periodo_context = make_update(text="/periodo 2099-10-01 2099-10-31")
    registros_update, registros_context = make_update(text="/registros")

    with (
        patch("nomina.bot.handlers.date", new=make_date_mock(today)),
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch(
            "nomina.bot.handlers._db",
            new=AsyncMock(
                side_effect=[records, Decimal("0"), Decimal("0"), records, records]
            ),
        ),
    ):
        await periodo_handler(periodo_update, periodo_context)
        await registros_handler(registros_update, registros_context)

    assert "Período" in periodo_update.message.reply_text.call_args[0][0]
    assert "Días registrados" in registros_update.message.reply_text.call_args[0][0]


async def test_django_payment_projection_handlers_preserve_calendar_patch_seam():
    from nomina.bot.handlers import anticipo_proyeccion_handler, pagofinal_handler

    anticipo_update, anticipo_context = make_update(text="/anticipo")
    pagofinal_update, pagofinal_context = make_update(text="/pagofinal")

    with (
        patch("nomina.bot.handlers.get_next_anticipo", return_value=None),
        patch("nomina.bot.handlers.get_next_nomina", return_value=None),
    ):
        await anticipo_proyeccion_handler(anticipo_update, anticipo_context)
        await pagofinal_handler(pagofinal_update, pagofinal_context)

    assert "No hay más anticipos" in anticipo_update.message.reply_text.call_args[0][0]
    assert "No hay más pagos" in pagofinal_update.message.reply_text.call_args[0][0]


@pytest.mark.parametrize(
    ("command_text", "db_result", "expected_reply"),
    [
        ("/periodo", None, "Uso: /periodo"),
        ("/periodo 2099-10-31 2099-10-01", None, "Fechas inválidas"),
        ("/periodo 2099-10-01 2099-10-31", [], "Sin registros entre"),
    ],
)
async def test_django_periodo_handler_rejects_invalid_or_empty_ranges(
    command_text, db_result, expected_reply
):
    from nomina.bot.handlers import periodo_handler

    update, context = make_update(text=command_text)

    with (
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch("nomina.bot.handlers._db", new=AsyncMock(return_value=db_result)),
    ):
        await periodo_handler(update, context)

    assert expected_reply in update.message.reply_text.call_args[0][0]


async def test_django_editar_handler_updates_daily_entry_and_rejects_bad_inputs():
    from nomina.bot.handlers import editar_handler

    valid_update, valid_context = make_update(text="/editar 2099-11-01 16 2 1.50")
    too_many_update, too_many_context = make_update(text="/editar 2099-11-01 16 2 1 9")
    invalid_update, invalid_context = make_update(text="/editar bad-date 16 2")

    with (
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch(
            "nomina.bot.handlers._db",
            new=AsyncMock(
                return_value=fake_record(
                    _REAL_DATE(2099, 11, 1), 16, Decimal("2"), Decimal("1.50")
                )
            ),
        ),
    ):
        await editar_handler(valid_update, valid_context)
    await editar_handler(too_many_update, too_many_context)
    await editar_handler(invalid_update, invalid_context)

    assert "Día guardado" in valid_update.message.reply_text.call_args[0][0]
    assert (
        "ya no modifica distancia" in too_many_update.message.reply_text.call_args[0][0]
    )
    assert "Parámetros inválidos" in invalid_update.message.reply_text.call_args[0][0]


async def test_django_editar_handler_reports_locked_period_error():
    from nomina.bot.handlers import editar_handler

    update, context = make_update(text="/editar 2099-11-01 16 2 1.50")

    with (
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch(
            "nomina.bot.handlers._db",
            new=AsyncMock(
                side_effect=[
                    fake_record(_REAL_DATE(2099, 11, 1)),
                    services.PeriodLockedError(
                        "No se puede modificar un registro dentro de un periodo cerrado."
                    ),
                ]
            ),
        ),
    ):
        await editar_handler(update, context)

    reply = update.message.reply_text.call_args[0][0]
    assert "No pude editar el día" in reply
    assert "período está cerrado" in reply


async def test_django_borrar_handler_covers_confirmation_paths():
    from nomina.bot.handlers import borrar_handler

    no_args_update, no_args_context = make_update(text="/borrar")
    invalid_update, invalid_context = make_update(text="/borrar bad-date")
    missing_update, missing_context = make_update(text="/borrar 2099-12-01")
    confirm_update, confirm_context = make_update(text="/borrar 2099-12-02 confirmar")
    dist_record = fake_record(_REAL_DATE(2099, 12, 2), dist_t1=1)

    await borrar_handler(no_args_update, no_args_context)
    await borrar_handler(invalid_update, invalid_context)
    with (
        patch(
            "nomina.bot.handlers._user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch(
            "nomina.bot.handlers._db",
            new=AsyncMock(side_effect=[None, dist_record, True]),
        ),
    ):
        await borrar_handler(missing_update, missing_context)
        await borrar_handler(confirm_update, confirm_context)

    assert "Uso: /borrar" in no_args_update.message.reply_text.call_args[0][0]
    assert "Fecha inválida" in invalid_update.message.reply_text.call_args[0][0]
    assert (
        "No había ningún registro" in missing_update.message.reply_text.call_args[0][0]
    )
    assert "eliminado" in confirm_update.message.reply_text.call_args[0][0]


async def test_smart_paste_handler_persists_extracted_data_and_edits_processing_message():
    from nomina.bot.handlers import smart_paste_handler
    from nomina.core.llm_parser import (
        DailyRecordExtract,
        SmartPastePayload,
        WeeklyDistanceExtract,
    )

    user_id = _TG_ID + 40
    source_text = (
        "2026-05-04 total pedidos 20 agrupados 4 propinas 5.50 "
        "distancia T1 18 base 1.25 T2 17 base 2.50 T3 3 base 3.75"
    )
    payload = SmartPastePayload(
        daily_records=[
            DailyRecordExtract(
                date=_REAL_DATE(2026, 5, 4),
                total_pedidos=20,
                agrupados=Decimal("4"),
                propinas=Decimal("5.50"),
            )
        ],
        weekly_distance=WeeklyDistanceExtract(
            week_date=_REAL_DATE(2026, 5, 4),
            t1=18,
            t1_base_pay=Decimal("1.25"),
            t2=17,
            t2_base_pay=Decimal("2.50"),
            t3=3,
            t3_base_pay=Decimal("3.75"),
        ),
        confidence="high",
        source_notes=["daily table and weekly distance found"],
    )
    update, context = make_update(text=source_text, user_id=user_id)
    processing_message = MagicMock()
    processing_message.edit_text = AsyncMock()
    update.message.reply_text.return_value = processing_message
    user = await db_call(services.get_or_create_user, user_id, "django_bot_user")

    with patch(
        "nomina.bot.handlers.llm_parser.parse_smart_paste", return_value=payload
    ):
        await smart_paste_handler(update, context)

    record = await db_call(services.get_by_fecha, user.id, _REAL_DATE(2026, 5, 4))

    update.message.reply_text.assert_awaited_once_with("Procesando...")
    assert record is not None
    assert record.total_pedidos == 20
    assert record.agrupados == Decimal("4")
    assert record.propinas == Decimal("5.50")
    assert (record.dist_t1, record.dist_t2, record.dist_t3) == (18, 17, 3)
    final_text = processing_message.edit_text.call_args[0][0]
    assert "Smart Paste" in final_text
    assert "1 día" in final_text
    assert "distancia semanal" in final_text


async def test_smart_paste_handler_reports_parse_failure_without_persisting_records():
    from nomina.bot.handlers import smart_paste_handler
    from nomina.core.llm_parser import SmartPasteValidationError

    user_id = _TG_ID + 41
    update, context = make_update(text="texto sin datos útiles", user_id=user_id)
    processing_message = MagicMock()
    processing_message.edit_text = AsyncMock()
    update.message.reply_text.return_value = processing_message

    with patch(
        "nomina.bot.handlers.llm_parser.parse_smart_paste",
        side_effect=SmartPasteValidationError("payload must include daily records"),
    ):
        await smart_paste_handler(update, context)

    records = await db_call(
        lambda: list(
            DailyRecord.objects.filter(user__telegram_profile__telegram_chat_id=user_id)
        )
    )
    update.message.reply_text.assert_awaited_once_with("Procesando...")
    assert records == []
    final_text = processing_message.edit_text.call_args[0][0]
    assert "No pude interpretar" in final_text
    assert "manual" in final_text


def test_django_bot_application_registers_migrated_command_handlers(settings):
    from nomina.bot.application import build_application

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"

    application = build_application()

    registered = {
        command
        for group in application.handlers.values()
        for handler in group
        for command in getattr(handler, "commands", set())
    }

    assert {"start", "dia", "distanciasem", "verificar", "ayuda"}.issubset(registered)


def test_django_bot_application_registers_mobile_entry_wizard_before_legacy_handlers(
    settings,
):
    from nomina.bot.application import build_application

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"

    application = build_application()
    handlers = application.handlers[0]
    mobile_entry_handler = handlers[0]

    assert isinstance(mobile_entry_handler, ConversationHandler)
    assert mobile_entry_handler.name == "mobile_entry_wizard"
    assert mobile_entry_handler.entry_points[0].commands == {"cargar"}
    assert handlers[1].commands == {"start"}


async def test_reject_unlinked_handler_stops_unlinked_commands_before_processing():
    from telegram.ext import ApplicationHandlerStop

    from nomina.bot.handlers import reject_unlinked_handler

    update, context = make_update(text="/hoy", user_id=_TG_ID + 92)

    with pytest.raises(ApplicationHandlerStop):
        await reject_unlinked_handler(update, context)

    assert "vincul" in update.message.reply_text.call_args[0][0]


async def test_reject_unlinked_handler_allows_linked_commands(user_factory):
    from nomina.bot.handlers import reject_unlinked_handler

    user = await db_call(user_factory, "linked_command", telegram_id=_TG_ID + 93)
    update, context = make_update(text="/hoy", user_id=await profile_chat_id(user))

    await reject_unlinked_handler(update, context)

    update.message.reply_text.assert_not_called()


def test_django_bot_application_registers_smart_paste_fallback_after_commands(settings):
    from nomina.bot.application import build_application
    from nomina.bot.handlers import smart_paste_handler

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"

    application = build_application()
    handlers = application.handlers[0]
    fallback = handlers[-1]
    raw_text_update = Update.de_json(
        {
            "update_id": 100,
            "message": {
                "message_id": 10,
                "date": 1,
                "chat": {"id": 1, "type": "private"},
                "from": {"id": 1, "is_bot": False, "first_name": "Tester"},
                "text": "2026-05-04 total pedidos 20",
            },
        },
        application.bot,
    )
    command_update = Update.de_json(
        {
            "update_id": 101,
            "message": {
                "message_id": 11,
                "date": 1,
                "chat": {"id": 1, "type": "private"},
                "from": {"id": 1, "is_bot": False, "first_name": "Tester"},
                "text": "/start",
                "entities": [{"type": "bot_command", "offset": 0, "length": 6}],
            },
        },
        application.bot,
    )

    assert isinstance(fallback, MessageHandler)
    assert fallback.callback is smart_paste_handler
    assert fallback.check_update(raw_text_update)
    assert not fallback.check_update(command_update)
    assert handlers[-2].commands == {"ayuda"}


def test_django_bot_application_registers_unlinked_guard_before_commands(settings):
    from nomina.bot.application import build_application
    from nomina.bot.handlers import reject_unlinked_handler

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"

    application = build_application()

    guard = application.handlers[-1][0]

    raw_command_update = Update.de_json(
        {
            "update_id": 102,
            "message": {
                "message_id": 12,
                "date": 1,
                "chat": {"id": 1, "type": "private"},
                "from": {"id": 1, "is_bot": False, "first_name": "Tester"},
                "text": "/hoy",
                "entities": [{"type": "bot_command", "offset": 0, "length": 4}],
            },
        },
        application.bot,
    )

    assert guard.callback is reject_unlinked_handler
    assert guard.check_update(raw_command_update)


def test_django_bot_application_uses_django_persistence(settings):
    from nomina.bot.application import build_application
    from nomina.bot.persistence import DjangoTelegramPersistence

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"

    application = build_application()

    assert isinstance(application.persistence, DjangoTelegramPersistence)


def test_run_bot_management_command_starts_polling(settings):
    from django.core.management import call_command

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"

    with (
        patch(
            "nomina.bot.management.commands.run_bot.registered_webhook_url",
            return_value="",
        ),
        patch("nomina.bot.management.commands.run_bot.build_application") as factory,
    ):
        application = factory.return_value
        call_command("run_bot")

    factory.assert_called_once_with(polling=True)
    application.run_polling.assert_called_once()


def test_run_bot_refuses_to_poll_when_telegram_has_a_webhook(settings):
    from io import StringIO

    from django.core.management import call_command

    stdout = StringIO()

    # Polling would delete the live webhook, so the command must not even build the bot.
    with (
        patch(
            "nomina.bot.management.commands.run_bot.registered_webhook_url",
            return_value="https://bot.example.com/telegram/webhook/",
        ),
        patch("nomina.bot.management.commands.run_bot.build_application") as factory,
    ):
        call_command("run_bot", stdout=stdout)

    factory.assert_not_called()
    assert "Telegram has a webhook registered" in stdout.getvalue()


def test_registered_webhook_url_reads_telegram_webhook_info(settings):
    from nomina.bot.management.commands.run_bot import registered_webhook_url

    settings.TELEGRAM_BOT_TOKEN = "123:test-token"
    response = MagicMock()
    response.json.return_value = {"ok": True, "result": {"url": "https://x.test/"}}

    with patch(
        "nomina.bot.management.commands.run_bot.httpx.get", return_value=response
    ) as get:
        assert registered_webhook_url() == "https://x.test/"

    get.assert_called_once_with(
        "https://api.telegram.org/bot123:test-token/getWebhookInfo", timeout=15
    )
    response.raise_for_status.assert_called_once()


@pytest.mark.parametrize("failure", ["status", "network"])
def test_registered_webhook_url_errors_never_expose_the_bot_token(settings, failure):
    import httpx
    from django.core.management.base import CommandError

    from nomina.bot.management.commands.run_bot import registered_webhook_url

    settings.TELEGRAM_BOT_TOKEN = "123:SECRET-TOKEN"
    url = "https://api.telegram.org/bot123:SECRET-TOKEN/getWebhookInfo"
    request = httpx.Request("GET", url)
    if failure == "status":
        response = httpx.Response(502, request=request)
        side_effect = None
        returned = response
    else:
        side_effect = httpx.ConnectError(f"cannot reach {url}", request=request)
        returned = None

    with (
        patch(
            "nomina.bot.management.commands.run_bot.httpx.get",
            return_value=returned,
            side_effect=side_effect,
        ),
        pytest.raises(CommandError) as raised,
    ):
        registered_webhook_url()

    # The exit is non-zero so `restart: on-failure` retries, without the token.
    assert "SECRET-TOKEN" not in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__ is True


async def _nomina_reply(today, records):
    from nomina.bot import report_handlers

    update = make_update()[0]
    with (
        patch.object(report_handlers, "date", new=make_date_mock(today)),
        patch.object(
            report_handlers,
            "_user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch.object(
            report_handlers,
            "_db",
            new=AsyncMock(side_effect=[records, Decimal("0"), Decimal("0"), []]),
        ),
    ):
        await report_handlers.nomina_handler(update, make_context())
    return update.message.reply_text.call_args[0][0]


async def test_nomina_guaranteed_minimum_counts_only_days_with_orders():
    today = _REAL_DATE(2026, 11, 20)
    records = [
        fake_record(_REAL_DATE(2026, 11, 2), total_pedidos=1, agrupados=Decimal("0")),
        fake_record(_REAL_DATE(2026, 11, 3), total_pedidos=1, agrupados=Decimal("0")),
        # A 0-order row only holds a synced week's distance; it is not worked.
        fake_record(_REAL_DATE(2026, 11, 8), total_pedidos=0, agrupados=Decimal("0")),
    ]

    text = await _nomina_reply(today, records)

    # 1400.88 * 2 / 30 = 93.39 guaranteed, minus 2 * 2.35 earned = 88.69 ajuste;
    # bruto = 4.70 + 175.00 vehicle + 88.69.
    assert "268,39 €" in text


async def test_nomina_without_worked_days_adds_no_vehicle_or_minimum():
    today = _REAL_DATE(2026, 11, 20)
    records = [
        fake_record(_REAL_DATE(2026, 11, 8), total_pedidos=0, agrupados=Decimal("0")),
    ]

    text = await _nomina_reply(today, records)

    assert "Bruto              :          0,00 €" in text


async def test_mes_without_worked_days_adds_no_vehicle():
    from nomina.bot import report_handlers

    today = _REAL_DATE(2026, 11, 20)
    # A 0-order row only holds a synced week's distance; it is not worked.
    records = [
        fake_record(_REAL_DATE(2026, 11, 8), total_pedidos=0, agrupados=Decimal("0")),
    ]
    update = make_update()[0]
    with (
        patch.object(report_handlers, "date", new=make_date_mock(today)),
        patch.object(
            report_handlers,
            "_user_from_update",
            new=AsyncMock(return_value=fake_user()),
        ),
        patch.object(
            report_handlers,
            "_db",
            new=AsyncMock(side_effect=[records, Decimal("0"), Decimal("0")]),
        ),
    ):
        await report_handlers.mes_handler(update, make_context())

    text = update.message.reply_text.call_args[0][0]
    assert "Bruto              :          0,00 €" in text
