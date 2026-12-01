from decimal import Decimal
from pathlib import Path


def test_services_package_keeps_legacy_public_imports():
    from nomina.core import services

    assert services.__file__.endswith(
        "services\\__init__.py"
    ) or services.__file__.endswith("services/__init__.py")
    assert services.calcular_simples(total=464, agrupados=Decimal("90")) == Decimal(
        "284"
    )
    assert "Path" not in services.__all__
    assert "ModuleType" not in services.__all__


def test_services_shared_constants_and_types_are_importable():
    from nomina.core.services.constants import (
        IRPF_RATE,
        SS_RATE,
        TARIFA_SIMPLE,
        VEHICULO,
    )
    from nomina.core.services.types import DiaInput, PeriodLockedError

    dia = DiaInput(total_pedidos=10, agrupados=Decimal("2"))

    assert TARIFA_SIMPLE == Decimal("2.35")
    # October 2026 payslip: "Gastos locomoción 175.00" and SS 4.70 + 0.15 (MEI)
    # + 0.10 + 1.55 = 6.50 %.
    assert VEHICULO == Decimal("175.00")
    assert SS_RATE == Decimal("0.0650")
    assert IRPF_RATE == Decimal("0.05")
    assert dia.propinas == Decimal("0")
    assert issubclass(PeriodLockedError, ValueError)


def test_services_package_has_no_monolith_or_dynamic_injection():
    import nomina.core.services as services

    services_dir = Path(services.__file__).parent

    assert not (services_dir / "implementation.py").exists()
    for module_path in services_dir.glob("*.py"):
        source = module_path.read_text(encoding="utf-8")
        assert "export_service_symbols" not in source
        assert "globals()" not in source


def test_services_facade_exports_are_explicit_and_domain_owned():
    import nomina.core.services as services
    from nomina.core.services import (
        math,
        records,
        targets,
        payments,
        profiles,
        verification,
    )
    from nomina.core.services.types import DiaInput, PeriodLockedError

    assert services.__all__ == [
        "ALERTA_UMBRAL",
        "Anticipo",
        "DailyRecord",
        "DiaInput",
        "IRPF_RATE",
        "MINIMO_GARANTIZADO_37H",
        "MonthlyRanking",
        "NominaRecord",
        "PaymentEntry",
        "PaymentProjection",
        "PayrollRates",
        "PayrollTotals",
        "PeriodLockedError",
        "PeriodSummary",
        "RANKING_PREMIOS",
        "RATE_SCHEDULE",
        "RETO_TIERS",
        "SS_RATE",
        "TARIFA_AGRUPADO",
        "TARIFA_DIST_T1",
        "TARIFA_DIST_T2",
        "TARIFA_DIST_T3",
        "TARIFA_SIMPLE",
        "TelegramProfile",
        "User",
        "VEHICULO",
        "VerificarInput",
        "WeeklyBonus",
        "WeeklyReportPayload",
        "WeeklyTarget",
        "_distribute",
        "_semana_inicio",
        "build_weekly_report_payload",
        "calcular_ajuste_minimo",
        "calcular_ajuste_y_total_anticipos",
        "calcular_bruto",
        "calcular_dist_bonus",
        "calcular_pedidos_reto",
        "calcular_premio_ranking",
        "calcular_retenciones",
        "calcular_reto_semanal",
        "calcular_simples",
        "calcular_totales",
        "close_payroll_period",
        "create_or_update",
        "create_or_update_many",
        "delete_by_fecha",
        "distribute_distancia_semanal",
        "ensure_date_unlocked",
        "evaluar_alertas",
        "generate_telegram_deep_link",
        "get_anticipos_mes",
        "get_by_fecha",
        "get_locked_dates",
        "get_mes",
        "get_next_payment",
        "get_or_create_user",
        "get_period_dist_bonus",
        "get_period_pedidos_reto",
        "get_periodo",
        "get_premio_ranking_mes",
        "get_premio_ranking_periodo",
        "get_reto_semanal_mes",
        "get_reto_semanal_periodo",
        "get_semana",
        "get_user_by_telegram_chat_id",
        "get_weekly_cumulative_distance_totals",
        "get_weekly_target",
        "is_date_locked",
        "link_telegram_profile",
        "pedidos_para_siguiente_reto",
        "proyectar_pago",
        "rates_for",
        "reto_week_starts",
        "save_anticipo",
        "save_monthly_ranking",
        "save_nomina_verification",
        "save_weekly_bonus",
        "save_weekly_target",
        "summarize_payroll_records",
        "target_to_tiers",
        "update_distancia",
        "verificar_nomina",
        "weekly_report_payload_from_dict",
        "weekly_report_payload_to_dict",
    ]
    assert math.calcular_simples.__module__ == "nomina.core.services.math"
    assert records.create_or_update.__module__ == "nomina.core.services.records"
    assert targets.save_weekly_bonus.__module__ == "nomina.core.services.targets"
    assert payments.proyectar_pago.__module__ == "nomina.core.services.payments"
    assert profiles.link_telegram_profile.__module__ == "nomina.core.services.profiles"
    assert (
        verification.save_nomina_verification.__module__
        == "nomina.core.services.verification"
    )
    assert services.DiaInput is DiaInput
    assert services.PeriodLockedError is PeriodLockedError
