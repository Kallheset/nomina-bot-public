from datetime import date
from decimal import Decimal


def test_math_module_exposes_pure_payroll_calculations():
    from nomina.core.services import math

    assert math.calcular_simples(12, Decimal("3")) == Decimal("6")
    assert math.calcular_dist_bonus(1, 2, 3) == Decimal("14.00")
    assert math.calcular_reto_semanal(111) == (110, Decimal("150.00"))
    assert math.calcular_premio_ranking(2) == Decimal("50.00")
    assert math.verificar_nomina(
        Decimal("10"),
        Decimal("5"),
        Decimal("40"),
        Decimal("10.01"),
        Decimal("5.00"),
        Decimal("39.99"),
    )["ok"]


def test_records_module_exposes_daily_record_and_lock_workflows():
    from nomina.core.models import DailyRecord
    from nomina.core.services import records

    assert records.DailyRecord is DailyRecord
    assert records._distribute(5, [10, 10, 30]) == [1, 1, 3]
    assert records._semana_inicio(date(2026, 6, 17)) == date(2026, 6, 15)
    assert records.calcular_pedidos_reto(10, 1, 2, 3) == 19


def test_targets_module_exposes_bonus_target_and_report_helpers():
    from nomina.core.services import targets
    from nomina.core.services.types import WeeklyReportPayload

    assert targets._select_weekly_report_target(
        95,
        [(90, Decimal("100.00")), (110, Decimal("150.00"))],
    ) == (110, Decimal("150.00"), False)

    payload = WeeklyReportPayload(
        user_id=1,
        semana_inicio=date(2026, 6, 15),
        semana_fin=date(2026, 6, 21),
        dias_cargados=2,
        total_pedidos=30,
        pedidos_reto=34,
        dist_bonus=Decimal("4.00"),
        propinas=Decimal("3.50"),
        reto_semanal_objetivo=90,
        reto_semanal_porcentaje=Decimal("37.78"),
        reto_semanal_premio=Decimal("100.00"),
        reto_semanal_logrado=False,
    )

    serialized = targets.weekly_report_payload_to_dict(payload)
    assert serialized["semana_inicio"] == "2026-06-15"
    assert targets.weekly_report_payload_from_dict(serialized) == payload


def test_payments_profiles_and_verification_modules_expose_domain_entrypoints():
    from nomina.core.payment_calendar import PaymentEntry
    from nomina.core.services import payments, profiles, verification

    assert payments.PaymentEntry is PaymentEntry
    assert payments.calcular_ajuste_minimo(
        Decimal("100"),
        Decimal("10"),
        Decimal("5"),
        Decimal("0"),
        Decimal("0"),
        1,
    ) == Decimal("0")
    assert profiles._available_auth_username.__name__ == "_available_auth_username"
    assert verification._decimal_payload(simples=Decimal("1.25")) == {"simples": "1.25"}
