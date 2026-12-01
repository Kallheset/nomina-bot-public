from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import partial

from asgiref.sync import sync_to_async
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from nomina.bot.messages import (
    wizard_cancelled_message,
    wizard_confirmation_prompt,
    wizard_date_prompt,
    wizard_income_prompt,
    wizard_invalid_confirmation_message,
    wizard_invalid_date_message,
    wizard_invalid_income_message,
    wizard_invalid_orders_message,
    wizard_orders_prompt,
    wizard_saved_message,
)
from nomina.core import services

ESPERANDO_FECHA, ESPERANDO_PEDIDOS, ESPERANDO_INGRESO, CONFIRMACION = range(4)
_WIZARD_KEY = "entry_wizard"


async def _db(func, *args, **kwargs):
    return await sync_to_async(partial(func, *args, **kwargs), thread_sensitive=True)()


async def _user_from_update(update: Update):
    tg_user = update.effective_user
    return await _db(services.get_user_by_telegram_chat_id, tg_user.id)


def _decimal_from_text(value: str) -> Decimal:
    return Decimal(value.strip().replace(",", "."))


def parse_entry_date(value: str, *, today: date | None = None) -> date:
    normalized = value.strip().lower()
    reference = today or date.today()
    if normalized == "hoy":
        return reference
    if normalized == "ayer":
        return reference - timedelta(days=1)
    try:
        if "/" in normalized:
            day, month, year = normalized.split("/")
            return date(int(year), int(month), int(day))
        return date.fromisoformat(normalized)
    except (TypeError, ValueError) as exc:
        raise ValueError("fecha inválida") from exc


def parse_orders(value: str) -> tuple[int, Decimal]:
    parts = value.replace(";", " ").split()
    if len(parts) == 1 and "," in parts[0]:
        parts = parts[0].split(",")
    if len(parts) != 2:
        raise ValueError("enviá total y agrupados")

    try:
        total_pedidos = int(parts[0])
        agrupados = _decimal_from_text(parts[1])
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("los valores deben ser numéricos") from exc

    if total_pedidos < 0 or agrupados < 0:
        raise ValueError("los valores no pueden ser negativos")
    services.DiaInput(total_pedidos=total_pedidos, agrupados=agrupados)
    return total_pedidos, agrupados


def parse_income(value: str) -> Decimal:
    try:
        income = _decimal_from_text(value)
    except InvalidOperation as exc:
        raise ValueError("el importe debe ser numérico") from exc
    if income < 0:
        raise ValueError("el importe no puede ser negativo")
    return income.quantize(Decimal("0.01"))


def format_entry_summary(data: dict) -> str:
    fecha = date.fromisoformat(data["fecha"])
    total_pedidos = int(data["total_pedidos"])
    agrupados = Decimal(str(data["agrupados"]))
    propinas = Decimal(str(data["propinas"]))
    simples = services.calcular_simples(total_pedidos, agrupados)
    lines = [
        "📋 *Resumen de la carga*",
        f"Fecha: {fecha.strftime('%d/%m/%Y')}",
        f"Total: {total_pedidos} pedidos",
        f"Simples: {simples:g}",
        f"Agrupados: {agrupados:g}",
        f"Propinas: {propinas:.2f} €",
    ]
    return "\n".join(lines)


async def start_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop(_WIZARD_KEY, None)
    await update.message.reply_text(wizard_date_prompt(), parse_mode=ParseMode.MARKDOWN)
    return ESPERANDO_FECHA


async def receive_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        fecha = parse_entry_date(update.message.text or "")
    except ValueError:
        await update.message.reply_text(
            wizard_invalid_date_message(), parse_mode=ParseMode.MARKDOWN
        )
        return ESPERANDO_FECHA

    context.user_data[_WIZARD_KEY] = {"fecha": fecha.isoformat()}
    await update.message.reply_text(
        wizard_orders_prompt(fecha), parse_mode=ParseMode.MARKDOWN
    )
    return ESPERANDO_PEDIDOS


async def receive_orders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        total_pedidos, agrupados = parse_orders(update.message.text or "")
    except ValueError as exc:
        await update.message.reply_text(
            wizard_invalid_orders_message(str(exc)), parse_mode=ParseMode.MARKDOWN
        )
        return ESPERANDO_PEDIDOS

    data = context.user_data.setdefault(_WIZARD_KEY, {})
    data["total_pedidos"] = total_pedidos
    data["agrupados"] = str(agrupados)
    await update.message.reply_text(
        wizard_income_prompt(), parse_mode=ParseMode.MARKDOWN
    )
    return ESPERANDO_INGRESO


async def receive_income(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        propinas = parse_income(update.message.text or "")
    except ValueError as exc:
        await update.message.reply_text(
            wizard_invalid_income_message(str(exc)), parse_mode=ParseMode.MARKDOWN
        )
        return ESPERANDO_INGRESO

    data = context.user_data.setdefault(_WIZARD_KEY, {})
    data["propinas"] = str(propinas)
    await update.message.reply_text(
        wizard_confirmation_prompt(format_entry_summary(data)),
        parse_mode=ParseMode.MARKDOWN,
    )
    return CONFIRMACION


async def handle_confirmation(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    answer = (update.message.text or "").strip().lower()
    if answer in {"no", "editar", "edit"}:
        context.user_data.pop(_WIZARD_KEY, None)
        await update.message.reply_text(
            wizard_date_prompt(), parse_mode=ParseMode.MARKDOWN
        )
        return ESPERANDO_FECHA
    if answer not in {"si", "sí", "s", "yes", "y"}:
        await update.message.reply_text(
            wizard_invalid_confirmation_message(), parse_mode=ParseMode.MARKDOWN
        )
        return CONFIRMACION

    data = context.user_data[_WIZARD_KEY]
    fecha = date.fromisoformat(data["fecha"])
    user = await _user_from_update(update)
    try:
        await _db(
            services.create_or_update,
            user.id,
            fecha,
            services.DiaInput(
                total_pedidos=int(data["total_pedidos"]),
                agrupados=Decimal(str(data["agrupados"])),
                propinas=Decimal(str(data["propinas"])),
            ),
        )
    except services.PeriodLockedError as exc:
        context.user_data.pop(_WIZARD_KEY, None)
        await update.message.reply_text(
            f"❌ No pude guardar el día: {exc}\nEl período está cerrado. Revisá el período o cargá una fecha editable."
        )
        return ConversationHandler.END
    context.user_data.pop(_WIZARD_KEY, None)
    await update.message.reply_text(wizard_saved_message(fecha))
    return ConversationHandler.END


async def cancel_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop(_WIZARD_KEY, None)
    await update.message.reply_text(wizard_cancelled_message())
    return ConversationHandler.END


def build_entry_conversation_handler() -> ConversationHandler:
    text_messages = filters.TEXT & ~filters.COMMAND
    states = {
        ESPERANDO_FECHA: [MessageHandler(text_messages, receive_date)],
        ESPERANDO_PEDIDOS: [MessageHandler(text_messages, receive_orders)],
        ESPERANDO_INGRESO: [MessageHandler(text_messages, receive_income)],
        CONFIRMACION: [MessageHandler(text_messages, handle_confirmation)],
    }
    return ConversationHandler(
        name="mobile_entry_wizard",
        persistent=True,
        entry_points=[CommandHandler("cargar", start_entry)],
        states=states,
        fallbacks=[CommandHandler("cancelar", cancel_entry)],
        conversation_timeout=timedelta(minutes=30),
    )
