from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from nomina.core.models import Anticipo
from nomina.core.payment_calendar import PaymentEntry, get_next_payment

from .constants import rates_for
from .math import (
    calcular_ajuste_minimo,
    calcular_retenciones,
    count_worked_days,
    get_period_dist_bonus,
)
from .records import get_periodo
from .types import (
    PaymentProjection,
    PeriodSummary,
    raise_period_locked_if_lock_validation,
)

__all__ = [
    "Anticipo",
    "PaymentEntry",
    "PaymentProjection",
    "PeriodSummary",
    "calcular_ajuste_minimo",
    "calcular_retenciones",
    "get_anticipos_mes",
    "get_next_payment",
    "proyectar_pago",
    "save_anticipo",
    "_get_anticipos_descontados",
    "_get_reto_periodo",
    "_summarize_period",
]


@transaction.atomic
def save_anticipo(
    user_id: int,
    fecha_cobro: date,
    importe: Decimal,
    periodo_inicio: date,
    periodo_fin: date,
    notas: str | None = None,
) -> Anticipo:
    try:
        return Anticipo.objects.create(
            user_id=user_id,
            fecha_cobro=fecha_cobro,
            importe=importe,
            periodo_inicio=periodo_inicio,
            periodo_fin=periodo_fin,
            notas=notas,
        )
    except ValidationError as exc:
        raise_period_locked_if_lock_validation(exc)
        raise


def get_anticipos_mes(user_id: int, year: int, month: int) -> list[Anticipo]:
    inicio = date(year, month, 1)
    fin = date(year, month, monthrange(year, month)[1])
    return list(
        Anticipo.objects.filter(
            user_id=user_id, fecha_cobro__gte=inicio, fecha_cobro__lte=fin
        ).order_by("fecha_cobro")
    )


def _get_reto_periodo(user_id: int, inicio: date, fin: date) -> Decimal:
    from .targets import get_reto_semanal_periodo

    return get_reto_semanal_periodo(user_id, inicio, fin)


def _get_anticipos_descontados(user_id: int, inicio: date, fin: date) -> Decimal:
    return sum(
        (
            anticipo.importe
            for anticipo in Anticipo.objects.filter(
                user_id=user_id, fecha_cobro__gte=inicio, fecha_cobro__lte=fin
            )
        ),
        Decimal("0"),
    )


def _summarize_period(user_id: int, inicio: date, fin: date) -> PeriodSummary:
    records = get_periodo(user_id, inicio, fin)
    total_pedidos = sum(record.total_pedidos for record in records)
    simples = sum((record.simples for record in records), Decimal("0"))
    agrupados = sum((record.agrupados for record in records), Decimal("0"))
    propinas = sum(
        (record.propinas or Decimal("0") for record in records), Decimal("0")
    )
    rates = rates_for(inicio)
    dist_bonus = get_period_dist_bonus(records, on=inicio)
    bruto_pedidos = (
        simples * rates.tarifa_simple + agrupados * rates.tarifa_agrupado + dist_bonus
    )
    return PeriodSummary(
        dias_cargados=count_worked_days(records),
        total_pedidos=total_pedidos,
        simples=simples,
        agrupados=agrupados,
        dist_bonus=dist_bonus,
        reto=_get_reto_periodo(user_id, inicio, fin),
        propinas=propinas,
        bruto_pedidos=bruto_pedidos,
    )


def proyectar_pago(
    user_id: int, entry: PaymentEntry | None = None, dias_mes: int = 30
) -> PaymentProjection | None:
    if entry is None:
        entry = get_next_payment()
    if entry is None:
        return None

    anticipo_summary = (
        _summarize_period(user_id, entry.anticipo_start, entry.anticipo_end)
        if entry.anticipo_start and entry.anticipo_end
        else None
    )
    nomina_summary = (
        _summarize_period(user_id, entry.nomina_start, entry.nomina_end)
        if entry.nomina_start and entry.nomina_end
        else None
    )

    retenciones_anticipo = Decimal("0")
    total_anticipo = Decimal("0")
    if anticipo_summary:
        bruto_anticipo = (
            anticipo_summary.bruto_pedidos
            + anticipo_summary.reto
            + anticipo_summary.propinas
        )
        retenciones_anticipo = calcular_retenciones(
            bruto_anticipo,
            Decimal("0"),
            anticipo_summary.propinas,
            on=entry.anticipo_start,
        )
        total_anticipo = bruto_anticipo - retenciones_anticipo

    vehiculo = Decimal("0")
    ajuste_minimo = Decimal("0")
    anticipos_descontados = Decimal("0")
    retenciones_nomina = Decimal("0")
    total_nomina = Decimal("0")
    if nomina_summary:
        vehiculo = rates_for(entry.nomina_start).vehiculo
        ajuste_minimo = calcular_ajuste_minimo(
            simples=nomina_summary.simples,
            agrupados=nomina_summary.agrupados,
            dist_bonus=nomina_summary.dist_bonus,
            reto_semanal=nomina_summary.reto,
            reto_mes=Decimal("0"),
            dias_trabajados=nomina_summary.dias_cargados,
            dias_mes=dias_mes,
            on=entry.nomina_start,
        )
        anticipos_descontados = _get_anticipos_descontados(
            user_id,
            date(entry.nomina_start.year, entry.nomina_start.month, 1),
            entry.nomina_end,
        )
        bruto_nomina = (
            nomina_summary.bruto_pedidos
            + nomina_summary.reto
            + nomina_summary.propinas
            + vehiculo
            + ajuste_minimo
        )
        retenciones_nomina = calcular_retenciones(
            bruto_nomina, vehiculo, nomina_summary.propinas, on=entry.nomina_start
        )
        total_nomina = bruto_nomina - retenciones_nomina - anticipos_descontados

    return PaymentProjection(
        entry=entry,
        anticipo=anticipo_summary,
        nomina=nomina_summary,
        retenciones_anticipo=retenciones_anticipo,
        vehiculo=vehiculo,
        ajuste_minimo=ajuste_minimo,
        anticipos_descontados=anticipos_descontados,
        retenciones_nomina=retenciones_nomina,
        total_anticipo=total_anticipo,
        total_nomina=total_nomina,
        total_proyectado=total_anticipo + total_nomina,
    )
