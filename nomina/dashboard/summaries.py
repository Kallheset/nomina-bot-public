from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class DashboardUser:
    id: int
    username: str | None
    telegram_id: int | None = None


@dataclass(frozen=True)
class WeeklyTargetTier:
    objetivo: int
    premio: Decimal


@dataclass(frozen=True)
class WeeklyBonusSummary:
    tier: int | None
    importe: Decimal
    logrado: bool
    realizados: int | None


@dataclass(frozen=True)
class WeeklyDailyRecord:
    fecha: date
    total_pedidos: int
    simples: Decimal
    agrupados: Decimal
    dist_t1: int
    dist_t2: int
    dist_t3: int
    dist_bonus: Decimal
    propinas: Decimal
    captured_at: object | None = None
    is_distance_used: bool = False


@dataclass(frozen=True)
class WeeklySummary:
    semana_inicio: date
    domingo: date
    dias_cargados: int
    dias_transcurridos: int
    total_pedidos: int
    pedidos_reto: int
    bruto_pedidos: Decimal
    bruto_total: Decimal
    total_earnings: Decimal = Decimal("0")
    retenciones: Decimal = Decimal("0")
    neto: Decimal = Decimal("0")
    dist_bonus: Decimal = Decimal("0")
    propinas: Decimal = Decimal("0")
    reto_semanal: Decimal = Decimal("0")
    target_tiers: tuple[WeeklyTargetTier, ...] = ()
    bonus: WeeklyBonusSummary | None = None
    records: tuple[WeeklyDailyRecord, ...] = ()


@dataclass(frozen=True)
class PeriodWeekSummary:
    semana: date
    pedidos_reto: int
    dist_bonus: Decimal
    propinas: Decimal
    reto: Decimal
    estado: str


@dataclass(frozen=True)
class PeriodHistoryItem:
    label: str
    bruto: float


@dataclass(frozen=True)
class AnticipoPeriodSummary:
    dias_cargados: int
    bruto_pedidos: Decimal
    dist_bonus: Decimal
    propinas: Decimal
    reto: Decimal
    reto_estimado: bool
    bruto_total: Decimal
    retenciones: Decimal
    neto: Decimal
    weeks: tuple[PeriodWeekSummary, ...] = ()
    historial: tuple[PeriodHistoryItem, ...] = ()
    is_final: bool = False
    total_pedidos: int = 0


@dataclass(frozen=True)
class MonthlyDashboardSummary:
    empty: bool
    mes_inicio: date
    mes_fin: date
    dias_trabajados: int
    dist: Decimal
    propinas: Decimal
    reto_semanal: Decimal
    reto_mes: Decimal
    ajuste: Decimal
    bruto_total: Decimal
    retenciones: Decimal
    anticipos: Decimal
    neto: Decimal
    weeks: tuple[PeriodWeekSummary, ...] = ()
    simples: Decimal = Decimal("0")
    agrupados: Decimal = Decimal("0")
    bruto_pedidos: Decimal = Decimal("0")
    vehiculo: Decimal = Decimal("0")
    total_pedidos: int = 0


@dataclass(frozen=True)
class OverviewMetric:
    label: str
    value: Decimal | int | str
    detail: str


@dataclass(frozen=True)
class OverviewAlert:
    level: str
    title: str
    detail: str


@dataclass(frozen=True)
class ExecutiveOverview:
    metrics: tuple[OverviewMetric, ...]
    alerts: tuple[OverviewAlert, ...]


def format_dashboard_user(user: DashboardUser) -> str:
    if user.username:
        return f"@{user.username} - id {user.id}"
    if user.telegram_id:
        return f"Telegram {user.telegram_id} - id {user.id}"
    return f"Usuario {user.id}"


def _format_order_count(total_pedidos: int | None) -> str:
    total = total_pedidos or 0
    noun = "pedido" if total == 1 else "pedidos"
    return f"{total} {noun}"


def build_executive_overview(
    *,
    weekly: WeeklySummary,
    anticipo: AnticipoPeriodSummary,
    monthly: MonthlyDashboardSummary,
    verifications: tuple[object, ...],
    payment_date: date,
    payment_period_start: date,
    payment_period_end: date,
) -> ExecutiveOverview:
    payment_label = (
        "Cobro final calendario" if anticipo.is_final else "Cobro estimado calendario"
    )
    payment_detail = (
        f"Periodo anterior: {payment_period_start:%d/%m/%Y} al {payment_period_end:%d/%m/%Y} · Nómina final registrada · Cobro {payment_date:%d/%m/%Y}"
        if anticipo.is_final
        else f"Periodo anterior: {payment_period_start:%d/%m/%Y} al {payment_period_end:%d/%m/%Y} · {anticipo.dias_cargados} días cargados · Cobro {payment_date:%d/%m/%Y}"
    )
    monthly_detail = f"{_format_order_count(monthly.total_pedidos)} – Bruto generado antes de retenciones y anticipos"
    payment_detail = f"{_format_order_count(anticipo.total_pedidos)} – {payment_detail}"
    metrics = (
        OverviewMetric(
            "Generado este mes",
            monthly.bruto_total,
            monthly_detail,
        ),
        OverviewMetric(
            "Neto mensual estimado",
            monthly.neto,
            "Estimación mensual; no es el próximo pago",
        ),
        OverviewMetric(
            payment_label,
            anticipo.neto,
            payment_detail,
        ),
        OverviewMetric(
            "Semana actual",
            weekly.total_pedidos,
            f"{weekly.dias_cargados}/{weekly.dias_transcurridos} días cargados · generación, no cobro",
        ),
    )
    alerts: list[OverviewAlert] = []
    if monthly.empty:
        alerts.append(
            OverviewAlert(
                "warning",
                "Mes sin registros",
                "Cargá al menos un día para ver el resumen mensual.",
            )
        )
    if weekly.dias_cargados < weekly.dias_transcurridos:
        alerts.append(
            OverviewAlert(
                "warning",
                "Faltan días por cargar",
                "Revisá si hay jornadas pendientes en la semana actual.",
            )
        )
    if anticipo.reto_estimado:
        alerts.append(
            OverviewAlert(
                "info",
                "Hay reto estimado",
                "El anticipo incluye una estimación de reto semanal.",
            )
        )
    if not verifications:
        alerts.append(
            OverviewAlert(
                "info",
                "Sin verificación guardada",
                "Todavía no hay verificación de nómina para este mes.",
            )
        )
    if not alerts:
        alerts.append(
            OverviewAlert(
                "success",
                "Sin pendientes visibles",
                "No detectamos alertas para este resumen.",
            )
        )
    return ExecutiveOverview(metrics=metrics, alerts=tuple(alerts))
