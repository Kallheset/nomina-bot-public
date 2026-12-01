from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import partial
import logging
from uuid import UUID

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import transaction
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes
from telegram.ext import ApplicationHandlerStop

from nomina.bot.messages import (
    AYUDA,
    msg_cobro,
    msg_dia,
    msg_distanciasem,
    msg_objetivos,
    msg_screenshot_preview,
    msg_verificar,
    legacy_entry_deprecation,
    uso_distanciasem,
    uso_editar,
)
from nomina.core import services
from nomina.core import llm_parser
from nomina.bot.handler_helpers import _db, _semana_inicio
from nomina.bot import report_handlers as _report_handlers
from nomina.core.payment_calendar import get_next_anticipo, get_next_nomina


logger = logging.getLogger(__name__)


async def _parse_smart_paste(text: str):
    return await sync_to_async(
        partial(llm_parser.parse_smart_paste, text), thread_sensitive=False
    )()


async def _user_from_update(update: Update):
    tg_user = update.effective_user
    return await _db(services.get_user_by_telegram_chat_id, tg_user.id)


async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if args:
        await _link_profile_from_start(update, args[0])
        return

    await update.message.reply_text(
        "¡Hola! Soy tu bot de nómina 🛵\nUsá /ayuda para ver los comandos disponibles."
    )


async def _link_profile_from_start(update: Update, raw_uuid: str) -> None:
    try:
        link_uuid = UUID(raw_uuid)
    except (TypeError, ValueError):
        await update.message.reply_text(
            "❌ El enlace es inválido o expiró. Generá uno nuevo desde el dashboard."
        )
        return

    tg_user = update.effective_user
    user = await _db(
        services.link_telegram_profile,
        link_uuid,
        tg_user.id,
        tg_user.username,
    )
    if user is None:
        await update.message.reply_text(
            "❌ El enlace es inválido o expiró. Generá uno nuevo desde el dashboard."
        )
        return

    await update.message.reply_text(
        "✅ Cuenta vinculada correctamente. Ya podés usar los comandos del bot."
    )


async def reject_unlinked_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = await _user_from_update(update)
    if user is not None:
        return

    await update.message.reply_text(UNLINKED_MESSAGE)
    raise ApplicationHandlerStop


async def ayuda_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(AYUDA, parse_mode=ParseMode.MARKDOWN)


async def smart_paste_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if not getattr(settings, "LLM_PARSER_ENABLED", True):
        await update.message.reply_text(
            "Smart Paste está desactivado temporalmente. Usá la carga manual por ahora."
        )
        return

    processing_message = await update.message.reply_text("Procesando...")
    try:
        payload = await _parse_smart_paste(update.message.text or "")
        user = await _user_from_update(update)
        saved_records, distance_records = await _db(
            _persist_smart_paste_payload, user.id, payload
        )
    except (llm_parser.SmartPasteParseError, llm_parser.SmartPasteValidationError):
        await processing_message.edit_text(
            "❌ No pude interpretar ese texto con Smart Paste. "
            "Probá de nuevo con más contexto o usá la carga manual."
        )
        return
    except services.PeriodLockedError as exc:
        await processing_message.edit_text(f"❌ No pude guardar los datos: {exc}")
        return
    except Exception:
        logger.exception("Error procesando Smart Paste")
        await processing_message.edit_text(
            "❌ Smart Paste falló mientras procesaba el texto. "
            "Probá de nuevo más tarde o usá la carga manual."
        )
        return

    await processing_message.edit_text(
        _format_smart_paste_summary(saved_records, distance_records, payload)
    )


@transaction.atomic
def _persist_smart_paste_payload(user_id: int, payload):
    saved_records = services.create_or_update_many(
        user_id,
        [
            (
                extracted.date,
                services.DiaInput(
                    total_pedidos=extracted.total_pedidos,
                    agrupados=extracted.agrupados,
                    propinas=extracted.propinas,
                ),
            )
            for extracted in payload.daily_records
        ],
    )

    distance_records = []
    if payload.weekly_distance is not None:
        week_start = _semana_inicio(payload.weekly_distance.week_date)
        distance_records = services.distribute_distancia_semanal(
            user_id,
            week_start,
            payload.weekly_distance.t1,
            payload.weekly_distance.t2,
            payload.weekly_distance.t3,
        )

    return saved_records, distance_records


PENDING_SCREENSHOTS_KEY = "pending_screenshots"
UNLINKED_MESSAGE = "🔗 Para usar el bot, registrate en el dashboard web y vinculá tu cuenta con /start <código>."

# Reads in progress, keyed by "<user id>:<capture id>". Photos of one Telegram
# album share a capture id, so they are collected here into a single preview.
# Process-local on purpose: only the polling bot reads album photos concurrently.
_screenshot_reads: dict[str, dict] = {}


def _screenshot_source(message):
    """Return (telegram_file_holder, mime_type) for a photo or an image document."""
    if message.photo:
        return message.photo[-1], "image/jpeg"
    document = getattr(message, "document", None)
    if document is not None and document.mime_type in llm_parser.SCREENSHOT_IMAGE_TYPES:
        return document, document.mime_type
    return None, None


GROUP_ALBUM_SCREENSHOTS_KEY = "group_album_screenshots"


def _screenshot_read_group(message, *, group_albums: bool) -> str:
    """Album photos join one read only where they can be merged (polling mode).

    The Celery webhook path handles each photo in its own blocking task, maybe in
    another worker, so there every photo keeps its own read and its own preview.
    """
    group_id = getattr(message, "media_group_id", None)
    if group_albums and group_id:
        return f"g{group_id}"
    return f"m{message.message_id}"


async def _persist_user_data_now(context, telegram_user_id: int) -> None:
    """Write user_data to the DB right away.

    Every update reloads user_data from the DB, while polling only flushes it
    every minute; without this a pending preview could vanish on the next message.
    """
    application = context.application
    application.mark_data_for_update_persistence(user_ids=telegram_user_id)
    await application.update_persistence()


async def _set_status(read, message, text: str, **kwargs) -> None:
    if read["status_message"] is None:
        read["status_message"] = await message.reply_text(text, **kwargs)
    else:
        await read["status_message"].edit_text(text, **kwargs)


def _screenshot_buttons(capture_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "✅ Guardar", callback_data=f"screenshot:save:{capture_id}"
                ),
                InlineKeyboardButton(
                    "✖️ Cancelar", callback_data=f"screenshot:cancel:{capture_id}"
                ),
            ]
        ]
    )


async def _read_screenshot(source, mime_type: str):
    tg_file = await source.get_file()
    image = bytes(await tg_file.download_as_bytearray())
    return await sync_to_async(
        partial(
            llm_parser.parse_metrics_screenshot, image, mime_type, today=date.today()
        ),
        thread_sensitive=False,
    )()


async def screenshot_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    message = update.message
    user = await _user_from_update(update)
    if user is None:
        await message.reply_text(UNLINKED_MESSAGE)
        return
    if not getattr(settings, "LLM_VISION_MODEL", ""):
        await message.reply_text(
            "La lectura de capturas no está configurada todavía. Usá /cargar por ahora."
        )
        return

    source, mime_type = _screenshot_source(message)
    if source is None:
        await message.reply_text("❌ Mandá la captura como foto o imagen PNG/JPG.")
        return
    if (source.file_size or 0) > llm_parser.MAX_SCREENSHOT_BYTES:
        await message.reply_text("❌ La imagen es demasiado grande. Mandala como foto.")
        return

    read_group = _screenshot_read_group(
        message,
        group_albums=bool(context.bot_data.get(GROUP_ALBUM_SCREENSHOTS_KEY, False)),
    )
    read_key = f"{user.id}:{read_group}"
    # Register before the first await so album photos join the same read.
    read = _screenshot_reads.get(read_key)
    if read is None:
        read = {
            # Named after the photo that opened the read, so an album photo
            # arriving after this preview was built opens its own preview
            # instead of replacing this one.
            "capture_id": f"m{message.message_id}",
            "status_message": None,
            "reading": 0,
            "finished": 0,
            "failed": 0,
            "crashed": 0,
            "records": {},
            "confidences": [],
        }
        _screenshot_reads[read_key] = read
        read["reading"] += 1
        try:
            read["status_message"] = await message.reply_text("Leyendo la captura...")
        except Exception:
            _screenshot_reads.pop(read_key, None)
            raise
    else:
        read["reading"] += 1

    try:
        payload = await _read_screenshot(source, mime_type)
    except (llm_parser.SmartPasteParseError, llm_parser.SmartPasteValidationError):
        read["failed"] += 1
    except Exception:
        logger.exception("Error leyendo captura de métricas")
        read["crashed"] += 1
    else:
        for record in payload.daily_records:
            read["records"][record.date.isoformat()] = record.model_dump(mode="json")
        read["confidences"].append(payload.confidence)
    read["reading"] -= 1
    read["finished"] += 1

    if read["reading"] > 0:
        await _set_status(
            read, message, f"Leyendo las capturas... ({read['finished']} listas)"
        )
        return
    _screenshot_reads.pop(read_key, None)
    try:
        await _show_screenshot_preview(
            update, context, user, read["capture_id"], read, message
        )
    except Exception:
        logger.exception("Error armando la vista previa de la captura")
        await _set_status(
            read,
            message,
            "❌ Falló la lectura de la captura. Probá de nuevo más tarde o usá /cargar.",
        )


async def _show_screenshot_preview(update, context, user, capture_id, read, message):
    if not read["records"]:
        if read["crashed"] and not read["failed"]:
            text = "❌ Falló la lectura de la captura. Probá de nuevo más tarde o usá /cargar."
        else:
            text = (
                "❌ No pude leer la captura con seguridad. "
                "Probá con una captura más nítida o usá /cargar."
            )
        await _set_status(read, message, text)
        return

    payload = llm_parser.SmartPastePayload.model_validate(
        {
            "daily_records": [read["records"][key] for key in sorted(read["records"])],
            "confidence": "medium" if "medium" in read["confidences"] else "high",
        }
    )
    dates = [record.date for record in payload.daily_records]
    stored = await _db(services.get_periodo, user.id, min(dates), max(dates))
    existing = {record.fecha: record for record in stored if record.fecha in dates}
    context.user_data.setdefault(PENDING_SCREENSHOTS_KEY, {})[capture_id] = (
        payload.model_dump(mode="json")
    )
    await _persist_user_data_now(context, update.effective_user.id)

    text = msg_screenshot_preview(payload, existing)
    unreadable = read["failed"] + read["crashed"]
    if unreadable:
        label = (
            "captura no se pudo leer"
            if unreadable == 1
            else "capturas no se pudieron leer"
        )
        text = f"⚠️ {unreadable} {label}; reenviala sola si la necesitás.\n\n{text}"
    await _set_status(read, message, text, reply_markup=_screenshot_buttons(capture_id))


async def screenshot_confirm_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    await query.answer()
    user = await _user_from_update(update)
    if user is None:
        await query.edit_message_text(UNLINKED_MESSAGE)
        return

    _, action, capture_id = (query.data.split(":", 2) + [""])[:3]
    pending = None
    if capture_id:
        pending = context.user_data.get(PENDING_SCREENSHOTS_KEY, {}).pop(
            capture_id, None
        )
    if pending is not None:
        await _persist_user_data_now(context, update.effective_user.id)
    if pending is None:
        await query.edit_message_text(
            "⚠️ Esta captura ya se procesó o expiró. Mandala de nuevo."
        )
        return
    if action == "cancel":
        await query.edit_message_text("Descarté la captura. No guardé nada.")
        return

    payload = llm_parser.SmartPastePayload.model_validate(pending)
    try:
        saved_records, _ = await _db(_persist_smart_paste_payload, user.id, payload)
    except services.PeriodLockedError as exc:
        await query.edit_message_text(f"❌ No pude guardar los datos: {exc}")
        return

    day_count = len(saved_records)
    day_label = "día" if day_count == 1 else "días"
    await query.edit_message_text(
        f"✅ Guardé {day_count} {day_label} desde la captura."
    )


def _format_smart_paste_summary(saved_records, distance_records, payload=None) -> str:
    day_count = len(saved_records)
    day_label = "día" if day_count == 1 else "días"
    lines = [f"✅ Smart Paste cargó {day_count} {day_label}."]
    if distance_records:
        lines.append("✅ También guardé la distancia semanal.")
    elif getattr(payload, "weekly_distance", None) is not None:
        lines.append("⚠️ No había días cargados para aplicar distancia semanal.")
    elif day_count == 0:
        lines.append("⚠️ No había días cargados para aplicar distancia semanal.")
    return "\n".join(lines)


async def dia_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        legacy_entry_deprecation("/dia"), parse_mode=ParseMode.MARKDOWN
    )


def _sync_report_handler_dependencies() -> None:
    _report_handlers.date = date
    _report_handlers._db = _db
    _report_handlers._semana_inicio = _semana_inicio
    _report_handlers._user_from_update = _user_from_update
    _report_handlers.get_next_anticipo = get_next_anticipo
    _report_handlers.get_next_nomina = get_next_nomina


async def hoy_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _sync_report_handler_dependencies()
    await _report_handlers.hoy_handler(update, context)


async def semana_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _sync_report_handler_dependencies()
    await _report_handlers.semana_handler(update, context)


async def mes_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _sync_report_handler_dependencies()
    await _report_handlers.mes_handler(update, context)


async def nomina_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _sync_report_handler_dependencies()
    await _report_handlers.nomina_handler(update, context)


async def periodo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _sync_report_handler_dependencies()
    await _report_handlers.periodo_handler(update, context)


async def registros_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _sync_report_handler_dependencies()
    await _report_handlers.registros_handler(update, context)


async def anticipo_proyeccion_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    _sync_report_handler_dependencies()
    await _report_handlers.anticipo_proyeccion_handler(update, context)


async def pagofinal_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _sync_report_handler_dependencies()
    await _report_handlers.pagofinal_handler(update, context)


async def verificar_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if len(args) < 3:
        await update.message.reply_text(
            "Uso: /verificar <simples> <agrupados> <bruto>\nEjemplo: /verificar 284 90 2284.81"
        )
        return
    try:
        data = services.VerificarInput(
            Decimal(args[0]), Decimal(args[1]), Decimal(args[2])
        )
    except (InvalidOperation, ValueError) as exc:
        await update.message.reply_text(f"❌ Parámetros inválidos: {exc}")
        return
    hoy = date.today()
    periodo_inicio = date(hoy.year, hoy.month, 1)
    periodo_fin = (
        date(hoy.year + 1, 1, 1) - timedelta(days=1)
        if hoy.month == 12
        else date(hoy.year, hoy.month + 1, 1) - timedelta(days=1)
    )
    user = await _user_from_update(update)
    records = await _db(services.get_mes, user.id, hoy.year, hoy.month)
    totales = (
        services.calcular_totales(records)
        if records
        else {
            "simples": Decimal("0"),
            "agrupados": Decimal("0"),
            "propinas": Decimal("0"),
        }
    )
    dist_real = (
        services.get_period_dist_bonus(records, on=periodo_inicio)
        if records
        else Decimal("0")
    )
    bruto_real = services.calcular_bruto(
        totales["simples"],
        totales["agrupados"],
        dist_bonus=dist_real,
        propinas=totales["propinas"],
        vehiculo=Decimal("0"),
        on=periodo_inicio,
    )
    await _db(
        services.save_nomina_verification,
        user.id,
        periodo_inicio,
        periodo_fin,
        data.simples,
        data.agrupados,
        data.bruto,
        expected_simples=totales["simples"],
        expected_agrupados=totales["agrupados"],
        expected_bruto=bruto_real,
        dist_bonus=dist_real,
        propinas=totales["propinas"],
    )
    await update.message.reply_text(
        msg_verificar(
            totales["simples"],
            totales["agrupados"],
            bruto_real,
            data.simples,
            data.agrupados,
            data.bruto,
            periodo=f"{hoy.strftime('%B %Y')}",
        ),
        parse_mode=ParseMode.MARKDOWN,
    )


async def reto_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    fecha_ref = date.today()
    if args and "-" in args[0]:
        fecha_ref = date.fromisoformat(args[0])
        args = args[1:]
    if len(args) < 2:
        await update.message.reply_text("Uso: /reto [fecha] <tier> <importe>")
        return
    try:
        tier, importe = int(args[0]), Decimal(args[1])
    except (ValueError, InvalidOperation):
        await update.message.reply_text("❌ Parámetros inválidos.")
        return
    user = await _user_from_update(update)
    inicio = _semana_inicio(fecha_ref)
    realizados = await _pedidos_semana(update.effective_user.id, fecha_ref)
    await _db(services.save_weekly_bonus, user.id, inicio, tier, importe, realizados)
    await update.message.reply_text(
        f"✅ Reto semanal guardado: semana {inicio.strftime('%d/%m')}–{(inicio + timedelta(days=6)).strftime('%d/%m')}, nivel {tier} → +{importe} €",
        parse_mode=ParseMode.MARKDOWN,
    )


async def ranking_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if not args:
        await update.message.reply_text("Uso: /ranking <puesto>\nEjemplo: /ranking 1")
        return
    try:
        puesto = int(args[0])
        if puesto not in (1, 2, 3):
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ El puesto debe ser 1, 2 o 3.")
        return
    user = await _user_from_update(update)
    mes = date.today().replace(day=1)
    premio = services.calcular_premio_ranking(puesto, on=mes)
    await _db(
        services.save_monthly_ranking,
        user.id,
        mes,
        puesto,
        premio,
    )
    await update.message.reply_text(
        f"✅ Ranking del mes guardado: {puesto}º puesto → +{premio} €"
    )


async def editar_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if len(args) < 3:
        await update.message.reply_text(uso_editar(), parse_mode=ParseMode.MARKDOWN)
        return
    if len(args) > 4:
        await update.message.reply_text(
            "⚠️ /editar ya no modifica distancia por día.\nUsá /distanciasem <fecha> <t1> <t2> <t3> para cargar el acumulado semanal de FLiiTS."
        )
        return
    try:
        fecha = date.fromisoformat(args[0])
        data = services.DiaInput(
            int(args[1]),
            Decimal(args[2]),
            Decimal(args[3]) if len(args) > 3 else Decimal("0"),
        )
    except (ValueError, InvalidOperation) as exc:
        await update.message.reply_text(f"❌ Parámetros inválidos: {exc}")
        return
    user = await _user_from_update(update)
    existing = await _db(services.get_by_fecha, user.id, fecha)
    if existing is None:
        await update.message.reply_text(
            f"⚠️ No existe un registro para {fecha.strftime('%d/%m/%Y')}. Usá /cargar para crear uno nuevo."
        )
        return
    try:
        record = await _db(services.create_or_update, user.id, fecha, data)
    except services.PeriodLockedError as exc:
        await update.message.reply_text(
            f"❌ No pude editar el día: {exc}\nEl período está cerrado. Revisá el período o elegí una fecha editable."
        )
        return
    await update.message.reply_text(msg_dia(record, fecha))


async def objetivos_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if len(args) < 6:
        await update.message.reply_text("Uso: /objetivos <p1> <p2> <p3> <m1> <m2> <m3>")
        return
    try:
        p1, p2, p3 = int(args[0]), int(args[1]), int(args[2])
        m1, m2, m3 = Decimal(args[3]), Decimal(args[4]), Decimal(args[5])
        if p1 <= p2 or p2 <= p3 or any(x <= 0 for x in (p1, p2, p3, m1, m2, m3)):
            raise ValueError
    except (ValueError, InvalidOperation):
        await update.message.reply_text("❌ Parámetros inválidos.")
        return
    user = await _user_from_update(update)
    inicio = _semana_inicio(date.today())
    await _db(services.save_weekly_target, user.id, inicio, p1, p2, p3, m1, m2, m3)
    await update.message.reply_text(
        msg_objetivos(
            inicio, inicio + timedelta(days=6), [(p1, m1), (p2, m2), (p3, m3)]
        ),
        parse_mode=ParseMode.MARKDOWN,
    )


async def cobro_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if not args:
        await update.message.reply_text("Uso: /cobro <importe> [<inicio> <fin>]")
        return
    try:
        importe = Decimal(args[0])
        if importe <= 0:
            raise ValueError("El importe debe ser positivo")
        fin = date.today() - timedelta(days=(date.today().weekday() - 3) % 7)
        inicio = fin - timedelta(days=13)
        if len(args) >= 3:
            inicio, fin = date.fromisoformat(args[1]), date.fromisoformat(args[2])
            if inicio > fin:
                raise ValueError("El inicio debe ser anterior al fin")
    except (InvalidOperation, ValueError) as exc:
        await update.message.reply_text(f"❌ Importe inválido: {exc}")
        return
    user = await _user_from_update(update)
    anticipo = await _db(
        services.save_anticipo, user.id, date.today(), importe, inicio, fin
    )
    anticipos = await _db(
        services.get_anticipos_mes, user.id, date.today().year, date.today().month
    )
    await update.message.reply_text(
        msg_cobro(anticipo, anticipos), parse_mode=ParseMode.MARKDOWN
    )


async def distanciasem_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    args = context.args or []
    if len(args) != 4:
        await update.message.reply_text(
            uso_distanciasem(), parse_mode=ParseMode.MARKDOWN
        )
        return
    try:
        fecha = date.fromisoformat(args[0])
        t1, t2, t3 = int(args[1]), int(args[2]), int(args[3])
        if any(value < 0 for value in (t1, t2, t3)):
            raise ValueError("los tramos no pueden ser negativos")
    except ValueError as exc:
        await update.message.reply_text(f"❌ Parámetros inválidos: {exc}")
        return

    user = await _user_from_update(update)
    semana_inicio = _semana_inicio(fecha)
    try:
        records = await _db(
            services.distribute_distancia_semanal, user.id, semana_inicio, t1, t2, t3
        )
    except services.PeriodLockedError as exc:
        await update.message.reply_text(f"❌ No pude guardar la distancia: {exc}")
        return
    if not records:
        await update.message.reply_text(
            f"⚠️ No hay registros en la semana de {semana_inicio.strftime('%d/%m/%Y')}. Cargá al menos un día con /cargar."
        )
        return
    await update.message.reply_text(
        msg_distanciasem(records, t1, t2, t3, semana_inicio),
        parse_mode=ParseMode.MARKDOWN,
    )


async def borrar_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if not args:
        await update.message.reply_text(
            "Uso: /borrar <fecha> [confirmar]\nEjemplo: /borrar 2026-05-18"
        )
        return
    try:
        fecha = date.fromisoformat(args[0])
    except ValueError:
        await update.message.reply_text("❌ Fecha inválida. Usá el formato YYYY-MM-DD.")
        return
    user = await _user_from_update(update)
    record = await _db(services.get_by_fecha, user.id, fecha)
    if record is None:
        await update.message.reply_text(
            f"⚠️ No había ningún registro para el {fecha.strftime('%d/%m/%Y')}."
        )
        return
    tiene_distancia = any([record.dist_t1, record.dist_t2, record.dist_t3])
    if tiene_distancia and not (len(args) > 1 and args[1].lower() == "confirmar"):
        await update.message.reply_text(
            f"⚠️ Este registro tiene distancia cargada. Para confirmar:\n`/borrar {fecha.isoformat()} confirmar`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    await _db(services.delete_by_fecha, user.id, fecha)
    msg = f"🗑️ Registro del {fecha.strftime('%d/%m/%Y')} eliminado."
    if tiene_distancia:
        msg += "\n⚠️ Los datos de distancia de esa semana fueron eliminados. Recargalos con /distanciasem."
    await update.message.reply_text(msg)


async def _pedidos_semana(telegram_id: int, hoy: date) -> int:
    user = await _db(services.get_user_by_telegram_chat_id, telegram_id)
    if user is None:
        return 0
    records = await _db(services.get_semana, user.id, _semana_inicio(hoy))
    return services.get_period_pedidos_reto(records)
