from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from asgiref.sync import sync_to_async
from telegram import Message, Update, User
from telegram.ext import ConversationHandler

from nomina.core import services
from nomina.core.models import DailyRecord

pytestmark = pytest.mark.django_db
_TG_ID = 990_100
_REAL_DATE = date


async def db_call(func, *args, **kwargs):
    return await sync_to_async(func, thread_sensitive=True)(*args, **kwargs)


def make_update(text="", user_id=_TG_ID, username="wizard_user"):
    user = MagicMock(spec=User)
    user.id = user_id
    user.username = username
    message = MagicMock(spec=Message)
    message.text = text
    message.reply_text = AsyncMock()
    update = MagicMock(spec=Update)
    update.effective_user = user
    update.message = message
    update.effective_message = message
    return update


def make_date_mock(today: date):
    mock_date = MagicMock(wraps=_REAL_DATE)
    mock_date.today.return_value = today
    mock_date.fromisoformat = _REAL_DATE.fromisoformat
    mock_date.side_effect = lambda *args, **kwargs: _REAL_DATE(*args, **kwargs)
    return mock_date


def test_mobile_entry_wizard_parsers_accept_valid_values_and_reject_bad_inputs():
    import nomina.bot.conversations as wizard

    today = _REAL_DATE(2099, 5, 7)
    assert wizard.parse_entry_date("hoy", today=today) == today
    assert wizard.parse_entry_date("ayer", today=today) == _REAL_DATE(2099, 5, 6)
    assert wizard.parse_entry_date("08/05/2099", today=today) == _REAL_DATE(2099, 5, 8)
    assert wizard.parse_entry_date("2099-05-09", today=today) == _REAL_DATE(2099, 5, 9)
    assert wizard.parse_orders("20 4") == (20, Decimal("4"))
    assert wizard.parse_orders("20,5") == (20, Decimal("5"))
    assert wizard.parse_income("8,50") == Decimal("8.50")
    assert "20 pedidos" in wizard.format_entry_summary(
        {
            "fecha": "2099-05-09",
            "total_pedidos": 20,
            "agrupados": "4",
            "propinas": "8.50",
        }
    )

    for parser, value, error in (
        (wizard.parse_entry_date, "mañana", "fecha"),
        (wizard.parse_orders, "-1 0", "negativo"),
        (wizard.parse_orders, "4 3", "demasiados"),
        (wizard.parse_income, "-1", "negativo"),
    ):
        with pytest.raises(ValueError, match=error):
            parser(value)


async def test_mobile_entry_wizard_walks_to_confirmation_without_saving_first():
    import nomina.bot.conversations as wizard

    handler = wizard.build_entry_conversation_handler()
    context = SimpleNamespace(user_data={})
    user = await db_call(services.get_or_create_user, _TG_ID, "wizard_user")

    assert isinstance(handler, ConversationHandler)
    assert set(handler.states) == {
        wizard.ESPERANDO_FECHA,
        wizard.ESPERANDO_PEDIDOS,
        wizard.ESPERANDO_INGRESO,
        wizard.CONFIRMACION,
    }
    assert handler.entry_points[0].commands == {"cargar"}
    assert (
        await wizard.start_entry(make_update("/cargar"), context)
        == wizard.ESPERANDO_FECHA
    )
    with patch(
        "nomina.bot.conversations.date", new=make_date_mock(_REAL_DATE(2099, 5, 7))
    ):
        assert (
            await wizard.receive_date(make_update("hoy"), context)
            == wizard.ESPERANDO_PEDIDOS
        )
    assert (
        await wizard.receive_orders(make_update("20 4"), context)
        == wizard.ESPERANDO_INGRESO
    )
    assert (
        await wizard.receive_income(make_update("8.50"), context) == wizard.CONFIRMACION
    )

    records = await db_call(lambda: list(DailyRecord.objects.filter(user_id=user.id)))
    assert context.user_data["entry_wizard"] == {
        "fecha": "2099-05-07",
        "total_pedidos": 20,
        "agrupados": "4",
        "propinas": "8.50",
    }
    assert records == []


async def test_mobile_entry_wizard_saves_only_after_explicit_confirmation():
    import nomina.bot.conversations as wizard

    user = await db_call(services.get_or_create_user, _TG_ID, "wizard_user")
    context = SimpleNamespace(
        user_data={
            "entry_wizard": {
                "fecha": "2099-05-10",
                "total_pedidos": 18,
                "agrupados": "3",
                "propinas": "4.25",
            }
        }
    )
    assert (
        await wizard.handle_confirmation(make_update("sí"), context)
        == ConversationHandler.END
    )

    record = await db_call(services.get_by_fecha, user.id, _REAL_DATE(2099, 5, 10))
    assert (record.total_pedidos, record.agrupados, record.propinas) == (
        18,
        Decimal("3.0"),
        Decimal("4.25"),
    )
    assert "entry_wizard" not in context.user_data


async def test_mobile_entry_wizard_confirmation_maps_saved_data_to_daily_service():
    import nomina.bot.conversations as wizard

    context = SimpleNamespace(
        user_data={
            "entry_wizard": {
                "fecha": "2099-05-12",
                "total_pedidos": 21,
                "agrupados": "4.5",
                "propinas": "7.75",
            }
        }
    )
    app_user = SimpleNamespace(id=123)

    with (
        patch(
            "nomina.bot.conversations._user_from_update",
            new=AsyncMock(return_value=app_user),
        ),
        patch("nomina.bot.conversations._db", new=AsyncMock()) as db_call_mock,
    ):
        assert (
            await wizard.handle_confirmation(make_update("yes"), context)
            == ConversationHandler.END
        )

    saved_input = db_call_mock.await_args.args[3]
    assert db_call_mock.await_args.args[:3] == (
        services.create_or_update,
        app_user.id,
        _REAL_DATE(2099, 5, 12),
    )
    assert saved_input == services.DiaInput(
        total_pedidos=21,
        agrupados=Decimal("4.5"),
        propinas=Decimal("7.75"),
    )
    assert "entry_wizard" not in context.user_data


async def test_mobile_entry_wizard_invalid_inputs_edit_loop_and_cancel_keep_state_clean():
    import nomina.bot.conversations as wizard

    context = SimpleNamespace(user_data={})
    assert (
        await wizard.receive_date(make_update("not-a-date"), context)
        == wizard.ESPERANDO_FECHA
    )
    assert (
        await wizard.receive_orders(make_update("4 3"), context)
        == wizard.ESPERANDO_PEDIDOS
    )
    assert (
        await wizard.receive_income(make_update("-1"), context)
        == wizard.ESPERANDO_INGRESO
    )

    context.user_data["entry_wizard"] = {
        "fecha": "2099-05-11",
        "total_pedidos": 10,
        "agrupados": "1",
        "propinas": "0",
    }
    assert (
        await wizard.handle_confirmation(make_update("editar"), context)
        == wizard.ESPERANDO_FECHA
    )
    assert "entry_wizard" not in context.user_data

    context.user_data["entry_wizard"] = {"fecha": "2099-05-11"}
    assert (
        await wizard.cancel_entry(make_update("/cancelar"), context)
        == ConversationHandler.END
    )
    assert "entry_wizard" not in context.user_data
