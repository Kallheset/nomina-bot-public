from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError

from nomina.core.payment_calendar import PaymentEntry
from nomina.core.period_locks import LOCK_ERROR_MESSAGE


class PeriodLockedError(ValueError):
    """Raised when a payroll mutation targets a closed payroll period."""


def raise_period_locked_if_lock_validation(exc: ValidationError) -> None:
    if LOCK_ERROR_MESSAGE in exc.messages:
        raise PeriodLockedError(
            "No se puede modificar un registro dentro de un periodo cerrado."
        ) from exc


@dataclass
class PeriodSummary:
    dias_cargados: int
    total_pedidos: int
    simples: Decimal
    agrupados: Decimal
    dist_bonus: Decimal
    reto: Decimal
    propinas: Decimal
    bruto_pedidos: Decimal


@dataclass
class PayrollTotals:
    dias_cargados: int
    total_pedidos: int
    pedidos_reto: int
    simples: Decimal
    agrupados: Decimal
    dist_bonus: Decimal
    propinas: Decimal
    reto_semanal: Decimal
    reto_mes: Decimal
    bruto_pedidos: Decimal
    vehiculo: Decimal
    ajuste_minimo: Decimal
    bruto_total: Decimal
    retenciones: Decimal
    anticipos: Decimal
    neto: Decimal


@dataclass(frozen=True)
class WeeklyReportPayload:
    user_id: int
    semana_inicio: date
    semana_fin: date
    dias_cargados: int
    total_pedidos: int
    pedidos_reto: int
    dist_bonus: Decimal
    propinas: Decimal
    reto_semanal_objetivo: int | None
    reto_semanal_porcentaje: Decimal
    reto_semanal_premio: Decimal
    reto_semanal_logrado: bool


@dataclass
class PaymentProjection:
    entry: PaymentEntry
    anticipo: PeriodSummary | None
    nomina: PeriodSummary | None
    retenciones_anticipo: Decimal
    vehiculo: Decimal
    ajuste_minimo: Decimal
    anticipos_descontados: Decimal
    retenciones_nomina: Decimal
    total_anticipo: Decimal
    total_nomina: Decimal
    total_proyectado: Decimal


@dataclass
class DiaInput:
    total_pedidos: int
    agrupados: Decimal
    propinas: Decimal = Decimal("0")
    dist_t1: int = 0
    dist_t2: int = 0
    dist_t3: int = 0

    def __post_init__(self) -> None:
        if self.total_pedidos < 0:
            raise ValueError("El total de pedidos no puede ser negativo")
        if self.agrupados < 0:
            raise ValueError("Los pedidos agrupados no pueden ser negativos")
        simples = Decimal(self.total_pedidos) - 2 * self.agrupados
        if simples < 0:
            raise ValueError("Los agrupados son demasiados para el total de pedidos")


@dataclass
class VerificarInput:
    simples: Decimal
    agrupados: Decimal
    bruto: Decimal


__all__ = [
    "DiaInput",
    "PaymentProjection",
    "PayrollTotals",
    "PeriodLockedError",
    "PeriodSummary",
    "VerificarInput",
    "WeeklyReportPayload",
]
