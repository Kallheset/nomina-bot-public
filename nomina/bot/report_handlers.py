from datetime import date, timedelta
from decimal import Decimal

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from nomina.bot.handler_helpers import _db, _semana_inicio, _user_from_update
from nomina.bot.messages import (
    msg_anticipo_proyeccion,
    msg_dia,
    msg_nomina,
    msg_pagofinal_proyeccion,
    msg_periodo,
    msg_registros,
    msg_semana,
)
from nomina.core import services
from nomina.core.services.math import count_worked_days
from nomina.core.payment_calendar import get_next_anticipo, get_next_nomina


async def hoy_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    hoy = date.today()
    user = await _user_from_update(update)
    record = await _db(services.get_by_fecha, user.id, hoy)
    if record is None:
        await update.message.reply_text(
            "No registraste nada hoy todavía. Usá /dia para hacerlo."
        )
        return
    await update.message.reply_text(msg_dia(record, hoy))


async def semana_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    hoy = date.today()
    inicio = _semana_inicio(hoy)
    fin = inicio + timedelta(days=6)
    user = await _user_from_update(update)
    records = await _db(services.get_semana, user.id, inicio)
    target = await _db(services.get_weekly_target, user.id, inicio)
    totales = services.calcular_totales(records)
    realizados = services.get_period_pedidos_reto(records)
    dist_total = services.get_period_dist_bonus(records)
    await update.message.reply_text(
        msg_semana(
            inicio,
            fin,
            totales["simples"] + totales["agrupados"],
            realizados,
            totales["propinas"],
            dist_total,
            services.target_to_tiers(target) if target else None,
        ),
        parse_mode=ParseMode.MARKDOWN,
    )


async def mes_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    hoy = date.today()
    user = await _user_from_update(update)
    records = await _db(services.get_mes, user.id, hoy.year, hoy.month)
    if not records:
        await update.message.reply_text("Sin registros este mes todavía.")
        return
    totales = services.calcular_totales(records)
    texto = msg_nomina(
        date(hoy.year, hoy.month, 1),
        hoy,
        totales["simples"],
        totales["agrupados"],
        services.get_period_dist_bonus(records),
        await _db(services.get_reto_semanal_mes, user.id, hoy.year, hoy.month),
        totales["propinas"],
        Decimal("0"),
        # A month whose rows only hold synced distance has no worked days.
        vehiculo=None if count_worked_days(records) else Decimal("0"),
        reto_mes=await _db(
            services.get_premio_ranking_mes, user.id, hoy.year, hoy.month
        ),
        dias_transcurridos=hoy.day,
    )
    await update.message.reply_text(texto)


async def nomina_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    hoy = date.today()
    user = await _user_from_update(update)
    records = await _db(services.get_mes, user.id, hoy.year, hoy.month)
    if not records:
        await update.message.reply_text("Sin registros este mes todavía.")
        return
    totales = services.calcular_totales(records)
    reto_semanal = await _db(
        services.get_reto_semanal_mes, user.id, hoy.year, hoy.month
    )
    reto_mes = await _db(services.get_premio_ranking_mes, user.id, hoy.year, hoy.month)
    anticipos = await _db(services.get_anticipos_mes, user.id, hoy.year, hoy.month)
    mes_inicio = date(hoy.year, hoy.month, 1)
    # 0-order rows only hold a synced week's distance, so they are not worked
    # days: they earn no share of the minimum, and a month without worked days
    # gets no vehicle allowance either.
    dias_trabajados = count_worked_days(records)
    ajuste, anticipos_total = services.calcular_ajuste_y_total_anticipos(
        totales["simples"],
        totales["agrupados"],
        services.get_period_dist_bonus(records),
        reto_semanal,
        reto_mes,
        dias_trabajados,
        anticipos,
        on=mes_inicio,
    )
    await update.message.reply_text(
        msg_nomina(
            mes_inicio,
            hoy,
            totales["simples"],
            totales["agrupados"],
            services.get_period_dist_bonus(records),
            reto_semanal,
            totales["propinas"],
            ajuste,
            vehiculo=None if dias_trabajados else Decimal("0"),
            reto_mes=reto_mes,
            anticipos=anticipos_total,
            dias_transcurridos=hoy.day,
        )
    )


async def periodo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if len(args) < 2:
        await update.message.reply_text(
            "Uso: /periodo <inicio> <fin>\nEjemplo: /periodo 2026-04-17 2026-04-30"
        )
        return
    try:
        inicio, fin = date.fromisoformat(args[0]), date.fromisoformat(args[1])
        if inicio > fin:
            raise ValueError("El inicio debe ser anterior al fin")
    except ValueError as exc:
        await update.message.reply_text(f"❌ Fechas inválidas: {exc}")
        return
    user = await _user_from_update(update)
    records = await _db(services.get_periodo, user.id, inicio, fin)
    if not records:
        await update.message.reply_text(
            f"Sin registros entre {inicio.strftime('%d/%m/%Y')} y {fin.strftime('%d/%m/%Y')}."
        )
        return
    totales = services.calcular_totales(records)
    await update.message.reply_text(
        msg_periodo(
            inicio,
            fin,
            totales["simples"],
            totales["agrupados"],
            services.get_period_dist_bonus(records),
            await _db(services.get_reto_semanal_periodo, user.id, inicio, fin),
            totales["propinas"],
            await _db(services.get_premio_ranking_periodo, user.id, inicio, fin),
        ),
        parse_mode=ParseMode.MARKDOWN,
    )


async def registros_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    hoy = date.today()
    inicio = _semana_inicio(hoy)
    mes_inicio = date(hoy.year, hoy.month, 1)
    user = await _user_from_update(update)
    await update.message.reply_text(
        msg_registros(
            inicio,
            inicio + timedelta(days=6),
            await _db(services.get_semana, user.id, inicio),
            mes_inicio,
            hoy,
            await _db(services.get_mes, user.id, hoy.year, hoy.month),
            hoy,
        ),
        parse_mode=ParseMode.MARKDOWN,
    )


async def anticipo_proyeccion_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    entry = get_next_anticipo()
    if entry is None:
        await update.message.reply_text(
            "No hay más anticipos programados en el calendario."
        )
        return
    user = await _user_from_update(update)
    await update.message.reply_text(
        msg_anticipo_proyeccion(await _db(services.proyectar_pago, user.id, entry)),
        parse_mode=ParseMode.MARKDOWN,
    )


async def pagofinal_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    entry = get_next_nomina()
    if entry is None:
        await update.message.reply_text(
            "No hay más pagos de nómina programados en el calendario."
        )
        return
    user = await _user_from_update(update)
    await update.message.reply_text(
        msg_pagofinal_proyeccion(await _db(services.proyectar_pago, user.id, entry)),
        parse_mode=ParseMode.MARKDOWN,
    )
