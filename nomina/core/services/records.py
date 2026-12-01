from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

from django.core.exceptions import ValidationError
from django.db import transaction

from nomina.core.models import DailyRecord, NominaRecord

from .math import (
    _semana_inicio,
    calcular_pedidos_reto,
    calcular_simples,
    get_period_dist_bonus,
    get_period_pedidos_reto,
    get_weekly_cumulative_distance_totals,
)
from .types import DiaInput, PeriodLockedError, raise_period_locked_if_lock_validation

__all__ = [
    "DailyRecord",
    "PeriodLockedError",
    "calcular_pedidos_reto",
    "calcular_simples",
    "close_payroll_period",
    "create_or_update",
    "create_or_update_many",
    "delete_by_fecha",
    "distribute_distancia_semanal",
    "ensure_date_unlocked",
    "get_by_fecha",
    "get_locked_dates",
    "get_mes",
    "get_period_dist_bonus",
    "get_period_pedidos_reto",
    "get_periodo",
    "get_semana",
    "get_weekly_cumulative_distance_totals",
    "is_date_locked",
    "update_distancia",
    "_distribute",
    "_semana_inicio",
]


@transaction.atomic
def close_payroll_period(
    user_id: int,
    periodo_inicio: date,
    periodo_fin: date,
    *,
    source: str = "manual",
    notes: str | None = None,
) -> NominaRecord:
    from nomina.core.models import User

    User.objects.select_for_update().get(id=user_id)
    return NominaRecord.objects.create(
        user_id=user_id,
        periodo_inicio=periodo_inicio,
        periodo_fin=periodo_fin,
        tipo="period_lock",
        estado="closed",
        source=source,
        notes=notes,
    )


def is_date_locked(user_id: int, fecha: date) -> bool:
    return NominaRecord.objects.filter(
        user_id=user_id,
        tipo="period_lock",
        estado="closed",
        periodo_inicio__lte=fecha,
        periodo_fin__gte=fecha,
    ).exists()


def get_locked_dates(user_id: int, fechas: Iterable[date]) -> set[date]:
    requested = set(fechas)
    if not requested:
        return set()

    locks = list(
        NominaRecord.objects.filter(
            user_id=user_id,
            tipo="period_lock",
            estado="closed",
            periodo_inicio__lte=max(requested),
            periodo_fin__gte=min(requested),
        ).values_list("periodo_inicio", "periodo_fin")
    )

    return {
        fecha
        for fecha in requested
        for periodo_inicio, periodo_fin in locks
        if periodo_inicio <= fecha <= periodo_fin
    }


def ensure_date_unlocked(user_id: int, fecha: date) -> None:
    from nomina.core.models import User

    User.objects.select_for_update().get(id=user_id)
    if is_date_locked(user_id, fecha):
        raise PeriodLockedError(
            "No se puede modificar un registro dentro de un periodo cerrado."
        )


@transaction.atomic
def create_or_update(user_id: int, fecha: date, data: DiaInput) -> DailyRecord:
    ensure_date_unlocked(user_id, fecha)
    simples = calcular_simples(data.total_pedidos, data.agrupados)
    try:
        record, created = DailyRecord.objects.update_or_create(
            user_id=user_id,
            fecha=fecha,
            defaults={
                "total_pedidos": data.total_pedidos,
                "agrupados": data.agrupados,
                "simples": simples,
                "propinas": data.propinas,
            },
            create_defaults={
                "total_pedidos": data.total_pedidos,
                "agrupados": data.agrupados,
                "simples": simples,
                "dist_t1": data.dist_t1,
                "dist_t2": data.dist_t2,
                "dist_t3": data.dist_t3,
                "propinas": data.propinas,
            },
        )
    except ValidationError as exc:
        raise_period_locked_if_lock_validation(exc)
        raise
    if created or record.dist_bonus is None:
        record.refresh_from_db()
    return record


@transaction.atomic
def create_or_update_many(
    user_id: int, entries: Iterable[tuple[date, DiaInput]]
) -> list[DailyRecord]:
    from nomina.core.models import User

    User.objects.select_for_update().get(id=user_id)
    materialized = list(entries)
    if not materialized:
        return []

    fechas = [fecha for fecha, _ in materialized]
    if get_locked_dates(user_id, fechas):
        raise PeriodLockedError(
            "No se puede modificar un registro dentro de un periodo cerrado."
        )

    records = []
    for fecha, data in materialized:
        records.append(create_or_update(user_id, fecha, data))

    return records


@transaction.atomic
def update_distancia(
    user_id: int, fecha: date, t1: int, t2: int, t3: int
) -> DailyRecord | None:
    ensure_date_unlocked(user_id, fecha)
    record = get_by_fecha(user_id, fecha)
    if record is None:
        return None
    record.dist_t1 = t1
    record.dist_t2 = t2
    record.dist_t3 = t3
    try:
        record.save(update_fields=["dist_t1", "dist_t2", "dist_t3", "updated_at"])
    except ValidationError as exc:
        raise_period_locked_if_lock_validation(exc)
        raise
    record.refresh_from_db()
    return record


@transaction.atomic
def delete_by_fecha(user_id: int, fecha: date) -> bool:
    ensure_date_unlocked(user_id, fecha)
    try:
        deleted, _ = DailyRecord.objects.filter(user_id=user_id, fecha=fecha).delete()
    except ValidationError as exc:
        raise_period_locked_if_lock_validation(exc)
        raise
    return deleted > 0


def get_by_fecha(user_id: int, fecha: date) -> DailyRecord | None:
    return DailyRecord.objects.filter(user_id=user_id, fecha=fecha).first()


def get_semana(user_id: int, semana_inicio: date) -> list[DailyRecord]:
    semana_fin = semana_inicio + timedelta(days=6)
    return list(
        DailyRecord.objects.filter(
            user_id=user_id, fecha__gte=semana_inicio, fecha__lte=semana_fin
        ).order_by("fecha")
    )


def get_periodo(user_id: int, inicio: date, fin: date) -> list[DailyRecord]:
    return list(
        DailyRecord.objects.filter(
            user_id=user_id, fecha__gte=inicio, fecha__lte=fin
        ).order_by("fecha")
    )


def get_mes(user_id: int, anio: int, mes: int) -> list[DailyRecord]:
    mes_inicio = date(anio, mes, 1)
    mes_fin = (
        date(anio + 1, 1, 1) - timedelta(days=1)
        if mes == 12
        else date(anio, mes + 1, 1) - timedelta(days=1)
    )
    return get_periodo(user_id, mes_inicio, mes_fin)


def _distribute(total: int, pedidos_per_day: list[int]) -> list[int]:
    n = len(pedidos_per_day)
    if not n or total == 0:
        return [0] * n
    week_total = sum(pedidos_per_day)
    if week_total == 0:
        return [0] * n
    shares = [total * pedidos / week_total for pedidos in pedidos_per_day]
    floors = [int(share) for share in shares]
    leftover = total - sum(floors)
    remainders = [share - floor for share, floor in zip(shares, floors)]
    for index in sorted(range(n), key=lambda i: remainders[i], reverse=True)[:leftover]:
        floors[index] += 1
    return floors


def distribute_distancia_semanal(
    user_id: int, semana_inicio: date, t1_total: int, t2_total: int, t3_total: int
) -> list[DailyRecord]:
    records = get_semana(user_id, semana_inicio)
    if not records:
        return []
    ultimo = records[-1]
    update_distancia(user_id, ultimo.fecha, t1_total, t2_total, t3_total)
    return get_semana(user_id, semana_inicio)
