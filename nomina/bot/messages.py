from datetime import date, timedelta
from decimal import Decimal

from nomina.core.models import Anticipo, DailyRecord
from nomina.core.services import (
    PaymentProjection,
    WeeklyReportPayload,
    calcular_bruto,
    calcular_dist_bonus,
    calcular_retenciones,
    pedidos_para_siguiente_reto,
    verificar_nomina,
)
from nomina.core.services.constants import rates_for


def _fmt(valor: Decimal) -> str:
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


DIAS_LARGOS_ES = [
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
]


def _fmt_fecha(fecha: date) -> str:
    return fecha.strftime("%d/%m/%Y")


def _fmt_fecha_larga(fecha: date) -> str:
    return f"{DIAS_LARGOS_ES[fecha.weekday()]} {_fmt_fecha(fecha)}"


def uso_editar() -> str:
    return (
        "Uso: /editar <fecha> <total> <agrupados> [propinas]\n"
        "📌 Formato esperado:\n"
        "`/editar <fecha> <total> <agrupados> [propinas]`\n"
        "La fecha va en formato YYYY-MM-DD. Si no indicás propinas, se usa propinas=0.\n"
        "Ejemplo: `/editar 2026-05-06 22 5.5 8.50`"
    )


def uso_distanciasem(requiere_fecha: bool = False) -> str:
    intro = (
        "📅 Especificá la semana a cargar:\n"
        if requiere_fecha
        else "📌 Formato esperado:\n"
    )
    return (
        intro
        + "Uso: /distanciasem <fecha> <t1> <t2> <t3>\n"
        + "`/distanciasem <fecha> <t1> <t2> <t3>`\n"
        + "La fecha puede ser cualquier fecha dentro de la semana que querés cargar.\n"
        + "Ejemplo: `/distanciasem 2026-05-05 18 17 3`"
    )


def legacy_entry_deprecation(command: str) -> str:
    return (
        f"⚠️ `{command}` ya no acepta carga directa de datos.\n"
        "Para evitar errores desde el móvil, usá el asistente guiado: /cargar"
    )


def wizard_date_prompt() -> str:
    return (
        "📝 Vamos a cargar tu día paso a paso.\n"
        "Primero indicá la fecha: `hoy`, `ayer`, `DD/MM/YYYY` o `YYYY-MM-DD`.\n"
        "Podés cancelar cuando quieras con /cancelar."
    )


def wizard_orders_prompt(fecha: date) -> str:
    return (
        f"📅 Fecha seleccionada: {_fmt_fecha_larga(fecha)}.\n"
        "Ahora indicá pedidos y agrupados: `<total> <agrupados>`.\n"
        "Ejemplo: `20 4`."
    )


def wizard_income_prompt() -> str:
    return "💵 Indicá las propinas del día. Ejemplo: `8,50`."


def wizard_confirmation_prompt(summary: str) -> str:
    return f"{summary}\n\n¿Confirmás la carga? Respondé `sí`, `no` o `editar`."


def wizard_cancelled_message() -> str:
    return "🛑 Carga cancelada. No se guardó ningún dato."


def wizard_saved_message(fecha: date) -> str:
    return f"✅ Día guardado para {_fmt_fecha_larga(fecha)}."


def wizard_invalid_date_message() -> str:
    return "❌ Fecha inválida. Usá `hoy`, `ayer`, `DD/MM/YYYY` o `YYYY-MM-DD`."


def wizard_invalid_orders_message(error: str) -> str:
    return f"❌ Pedidos inválidos: {error}\nEnviá `<total> <agrupados>`, por ejemplo `20 4`."


def wizard_invalid_income_message(error: str) -> str:
    return f"❌ Propinas inválidas: {error}\nEnviá un importe, por ejemplo `8,50`."


def wizard_invalid_confirmation_message() -> str:
    return "❌ Respondé `sí` para guardar o `editar` para empezar de nuevo."


def msg_dia(record: DailyRecord, fecha: date) -> str:
    propinas = record.propinas or Decimal("0")
    rates = rates_for(fecha)
    bruto_dia = calcular_bruto(
        record.simples,
        record.agrupados,
        propinas=propinas,
        vehiculo=Decimal("0"),
        on=fecha,
    )
    lines = [
        "✅ Día guardado",
        f"Fecha registrada: {_fmt_fecha_larga(fecha)}",
        "",
        "📦 *Tipo de pedido*",
        f"  Simples   : `{record.simples:g}`   × {_fmt(rates.tarifa_simple)} € = {_fmt(record.simples * rates.tarifa_simple)} €",
        f"  Agrupados : `{record.agrupados:g}`   × {_fmt(rates.tarifa_agrupado)} € = {_fmt(record.agrupados * rates.tarifa_agrupado)} €",
        f"  Total     : {record.total_pedidos} pedidos",
        "",
        "🛣 *Distancia*",
        f"  Se carga por semana con `/distanciasem {fecha.isoformat()} <t1> <t2> <t3>`",
    ]
    if propinas > 0:
        lines += ["", f"💵 *Propinas*: {_fmt(propinas)} €"]
    lines += [
        "",
        "💰 *Bruto estimado del día*",
        f"  Total     :  {_fmt(bruto_dia)} €",
        "  _(sin distancia, retos ni vehículo)_",
    ]
    return "\n".join(lines)


def msg_cobro(anticipo: Anticipo, anticipos_mes: list[Anticipo]) -> str:
    total_mes = sum((a.importe for a in anticipos_mes), Decimal("0"))
    lines = [
        "✅ *Anticipo registrado*",
        "",
        f"  Importe : {_fmt(anticipo.importe)} €",
        f"  Fecha   : {anticipo.fecha_cobro.strftime('%d/%m/%Y')}",
        f"  Período : {anticipo.periodo_inicio.strftime('%d/%m')} – {anticipo.periodo_fin.strftime('%d/%m/%Y')}",
    ]
    if len(anticipos_mes) > 1:
        lines.append(f"  Total : {_fmt(total_mes)} €")
    return "\n".join(lines)


def msg_semana(
    semana_inicio: date,
    semana_fin: date,
    total_pedidos: int,
    realizados: int,
    propinas_total: Decimal,
    dist_total: Decimal,
    tiers=None,
) -> str:
    effective_tiers = (
        tiers if tiers is not None else rates_for(semana_inicio).reto_tiers
    )
    faltantes = pedidos_para_siguiente_reto(realizados, effective_tiers)
    lines = [
        f"📅 Semana {semana_inicio.strftime('%d/%m')} – {semana_fin.strftime('%d/%m/%Y')}",
        "",
        f"Pedidos realizados : {total_pedidos}",
        "",
    ]
    for objetivo, premio in effective_tiers:
        lines.append(
            f"{objetivo:>3} ped → {_fmt(premio):>6} € : faltan {faltantes[objetivo]}"
        )
    lines += [
        "",
        f"Propinas semana  : {_fmt(propinas_total)} €",
        f"Distancia semana : {_fmt(dist_total)} €",
    ]
    return "\n".join(lines)


def format_weekly_report_message(payload: WeeklyReportPayload) -> str:
    if payload.reto_semanal_objetivo is None:
        reto_line = "Reto semanal        : sin objetivo configurado"
    else:
        status = " ✅" if payload.reto_semanal_logrado else ""
        reto_line = (
            "Reto semanal        : "
            f"{payload.pedidos_reto}/{payload.reto_semanal_objetivo} "
            f"({_fmt(payload.reto_semanal_porcentaje)}%){status}"
        )

    return "\n".join(
        [
            "📊 *Resumen semanal*",
            f"Semana {payload.semana_inicio.strftime('%d/%m')} – {payload.semana_fin.strftime('%d/%m/%Y')}",
            "",
            f"Días cargados       : {payload.dias_cargados}",
            f"Pedidos registrados : {payload.total_pedidos}",
            f"Pedidos para reto   : {payload.pedidos_reto}",
            reto_line,
            f"Premio potencial    : {_fmt(payload.reto_semanal_premio)} €",
            "",
            f"Distancia           : {_fmt(payload.dist_bonus)} €",
            f"Propinas            : {_fmt(payload.propinas)} €",
        ]
    )


def format_fliits_sync_summary(summary) -> str:
    message = (
        "Sync complete: "
        f"{len(summary.updated_dates)} updated, "
        f"{len(summary.skipped_locked_dates)} skipped"
    )
    target_counts = (
        len(summary.updated_target_weeks),
        len(summary.skipped_locked_target_weeks),
        len(summary.dry_run_target_weeks),
    )
    if any(target_counts):
        message += (
            f"; targets: {target_counts[0]} updated, "
            f"{target_counts[1]} skipped, {target_counts[2]} dry-run"
        )
    return message


def format_fliits_sync_error(error: BaseException) -> str:
    return f"Sync failed: {error.__class__.__name__}"


def _fmt_amount(value) -> str:
    """Format a decimal without trailing zeros: Decimal('5.0') -> '5'."""
    text = f"{Decimal(value):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _with_previous(new_text: str, new_value, old_value, old_text: str) -> str:
    return new_text if new_value == old_value else f"{new_text} (antes {old_text})"


def msg_screenshot_preview(payload, existing=None) -> str:
    """Preview of the days read from a screenshot.

    ``existing`` maps each date already stored to its record, so the preview
    shows which days are new and the previous value of every field that changes.
    """
    existing = existing or {}
    lines = ["📸 Esto es lo que leí de la captura:", ""]
    for record in sorted(payload.daily_records, key=lambda r: r.date):
        pedidos = f"{record.total_pedidos} pedidos"
        agrupados = f"{_fmt_amount(record.agrupados)} agrupados"
        propinas = f"{Decimal(record.propinas):.2f} € propinas"
        stored = existing.get(record.date)
        if stored is None:
            label = "nuevo"
        else:
            unchanged = (
                stored.total_pedidos == record.total_pedidos
                and Decimal(stored.agrupados) == Decimal(record.agrupados)
                and Decimal(stored.propinas) == Decimal(record.propinas)
            )
            label = "ya cargado, sin cambios" if unchanged else "ya cargado"
            pedidos = _with_previous(
                pedidos,
                record.total_pedidos,
                stored.total_pedidos,
                str(stored.total_pedidos),
            )
            agrupados = _with_previous(
                agrupados,
                Decimal(record.agrupados),
                Decimal(stored.agrupados),
                _fmt_amount(stored.agrupados),
            )
            propinas = _with_previous(
                propinas,
                Decimal(record.propinas),
                Decimal(stored.propinas),
                f"{Decimal(stored.propinas):.2f} €",
            )
        lines.append(
            f"• {record.date.strftime('%d/%m/%Y')} ({label}): "
            f"{pedidos} · {agrupados} · {propinas}"
        )
    lines.append("")
    if existing:
        lines.append("Los días ya cargados se reemplazan con estos valores.")
    lines.append("¿Lo guardo?")
    return "\n".join(lines)


def msg_nomina(
    periodo_inicio: date,
    periodo_fin: date,
    simples: Decimal,
    agrupados: Decimal,
    dist_bonus: Decimal,
    reto_semanal: Decimal,
    propinas: Decimal,
    ajuste_minimo: Decimal,
    vehiculo: Decimal | None = None,
    reto_mes: Decimal = Decimal("0"),
    anticipos: Decimal = Decimal("0"),
    dias_mes: int = 30,
    dias_transcurridos: int | None = None,
) -> str:
    if vehiculo is None:
        vehiculo = rates_for(periodo_inicio).vehiculo
    bruto = calcular_bruto(
        simples,
        agrupados,
        dist_bonus,
        reto_semanal,
        reto_mes,
        vehiculo,
        propinas,
        ajuste_minimo,
        on=periodo_inicio,
    )
    retenciones = calcular_retenciones(bruto, vehiculo, propinas, on=periodo_inicio)
    neto = bruto - retenciones - anticipos
    return "\n".join(
        [
            f"📋 Proyección nómina {periodo_inicio.strftime('%B %Y')}",
            f"Período: {periodo_inicio.strftime('%d/%m')} – {periodo_fin.strftime('%d/%m')}",
            f"Pedidos simples    : {simples:>5g}",
            f"Pedidos agrupados  : {agrupados:>5g}",
            f"Compensación dist. :         +  {_fmt(dist_bonus)} €",
            f"Bruto              :          {_fmt(bruto)} €",
            f"Neto estimado      :          {_fmt(neto)} €",
        ]
    )


def msg_verificar(
    simples_real: Decimal,
    agrupados_real: Decimal,
    bruto_real: Decimal,
    simples_nomina: Decimal,
    agrupados_nomina: Decimal,
    bruto_nomina: Decimal,
    periodo: str = "",
) -> str:
    resultado = verificar_nomina(
        simples_real,
        agrupados_real,
        bruto_real,
        simples_nomina,
        agrupados_nomina,
        bruto_nomina,
    )
    diffs = resultado["diferencias"]
    conclusion = (
        "Todo cuadra. ✅"
        if resultado["ok"]
        else "⚠️ Hay diferencias. Revisá con FLiiTS."
    )
    return (
        f"```\n🔍 Verificación nómina{' ' + periodo if periodo else ''}\n"
        f"Simples  : {simples_real:g} {simples_nomina:g} {diffs['simples']:g}\n"
        f"Agrupados: {agrupados_real:g} {agrupados_nomina:g} {diffs['agrupados']:g}\n"
        f"Bruto    : {_fmt(bruto_real)} {_fmt(bruto_nomina)} {_fmt(diffs['bruto'])}\n"
        f"{conclusion}\n```"
    )


def msg_objetivos(semana_inicio: date, semana_fin: date, tiers: list) -> str:
    lines = [
        "✅ *Objetivos de la semana configurados*",
        f"Semana: {semana_inicio.strftime('%d/%m')} – {semana_fin.strftime('%d/%m/%Y')}",
        "",
    ]
    lines += [f"{pedidos} pedidos → +{_fmt(premio)} €" for pedidos, premio in tiers]
    return "\n".join(lines)


def msg_periodo(
    periodo_inicio: date,
    periodo_fin: date,
    simples: Decimal,
    agrupados: Decimal,
    dist_bonus: Decimal,
    reto_semanal: Decimal,
    propinas: Decimal,
    reto_mes: Decimal = Decimal("0"),
) -> str:
    bruto = calcular_bruto(
        simples,
        agrupados,
        dist_bonus=dist_bonus,
        reto_semanal=reto_semanal,
        reto_mes=reto_mes,
        vehiculo=Decimal("0"),
        propinas=propinas,
        on=periodo_inicio,
    )
    return f"📅 Período {periodo_inicio.strftime('%d/%m')} – {periodo_fin.strftime('%d/%m/%Y')}\nReto semanal*: +{_fmt(reto_semanal)}\nTotal     :  {_fmt(bruto)} €"


def msg_registros(
    semana_inicio: date,
    semana_fin: date,
    registros_semana: list,
    mes_inicio: date,
    mes_fin: date,
    registros_mes: list,
    hoy: date,
) -> str:
    return f"📋 *Días registrados — semana {semana_inicio.strftime('%d/%m')}–{semana_fin.strftime('%d/%m')}*\n{len(registros_semana)} registros esta semana\n{len(registros_mes)} registros este mes"


def msg_distanciasem(
    records: list[DailyRecord],
    t1_total: int,
    t2_total: int,
    t3_total: int,
    semana_inicio: date,
) -> str:
    semana_fin = semana_inicio + timedelta(days=6)
    ultimo = records[-1]
    total_bonus = calcular_dist_bonus(t1_total, t2_total, t3_total, on=semana_inicio)
    return "\n".join(
        [
            "✅ *Acumulado semanal de distancia guardado*",
            f"Semana {semana_inicio.strftime('%d/%m')} – {semana_fin.strftime('%d/%m/%Y')}",
            f"Guardado en el último día con registro: *{ultimo.fecha.strftime('%d/%m/%Y')}*",
            f"Acumulado cargado: T1=`{t1_total}` · T2=`{t2_total}` · T3=`{t3_total}`",
            f"💰 Distancia semana total: *{_fmt(total_bonus)} €*",
        ]
    )


def msg_anticipo_proyeccion(proj: PaymentProjection) -> str:
    if proj.anticipo is None:
        return "❌ El próximo pago no incluye anticipo."
    return f"💸 *Próximo anticipo* — {proj.entry.payment_date.strftime('%d/%m/%Y')}\n💰 *Neto estimado : {_fmt(proj.total_anticipo)} €*"


def msg_pagofinal_proyeccion(proj: PaymentProjection) -> str:
    if proj.nomina is None:
        return "❌ El próximo pago no incluye nómina."
    return f"📋 *Pago final (nómina)* — {proj.entry.payment_date.strftime('%d/%m/%Y')}\n💰 *Neto estimado : {_fmt(proj.total_nomina)} €*"


AYUDA = """\
📋 *Comandos disponibles*

/cargar — Cargar un día con asistente guiado
📸 Mandá una captura de *Métricas* de la app FLiiTS para cargar varios días
/dia — Ver ayuda para migrar al asistente guiado
/distanciasem — Ver ayuda para migrar al asistente guiado
/objetivos `<p1> <p2> <p3> <m1> <m2> <m3>`
/cobro `<importe> [<inicio> <fin>]`
/periodo `<inicio> <fin>`
/hoy — Ver lo registrado hoy
/semana — Resumen semanal + progreso reto
/mes — Acumulado del mes
/registros — Ver qué días están cargados
/anticipo — Proyección del próximo anticipo
/pagofinal — Proyección del próximo pago de nómina
/nomina — Proyección nómina del mes actual
/verificar `<simples> <agrupados> <bruto>` — Comparar con nómina recibida
/reto `<tier> <importe>` — Registrar reto semanal logrado
/ranking `<puesto>` — Registrar puesto en ranking del mes
/editar `<fecha> <total> <agrupados> [propinas]` — Corregir un día
/borrar `<fecha> [confirmar]` — Eliminar el registro de un día
/ayuda — Este mensaje
"""
