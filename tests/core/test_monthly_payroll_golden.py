from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from nomina.core.services import summarize_payroll_records


def test_april_2026_paid_nomina_golden_breakdown():
    records = (
        SimpleNamespace(
            fecha=date(2026, 4, 30),
            total_pedidos=464,
            simples=Decimal("284.0"),
            agrupados=Decimal("90.0"),
            dist_t1=64,
            dist_t2=86,
            dist_t3=27,
            propinas=Decimal("111.11"),
        ),
    )

    totals = summarize_payroll_records(
        records,
        reto_semanal=Decimal("600.00"),
        reto_mes=Decimal("100.00"),
        vehiculo=Decimal("170.00"),
        ajuste_minimo=Decimal("2.50"),
        anticipos=Decimal("1268.56"),
        retenciones_override=Decimal("229.38"),
    )

    assert totals.simples == Decimal("284.0")
    assert totals.agrupados == Decimal("90.0")
    assert totals.bruto_pedidos == Decimal("1301.20")
    assert totals.dist_bonus == Decimal("317.00")
    assert totals.reto_semanal == Decimal("600.00")
    assert totals.reto_mes == Decimal("100.00")
    assert totals.vehiculo == Decimal("170.00")
    assert totals.propinas == Decimal("111.11")
    assert totals.ajuste_minimo == Decimal("2.50")
    assert totals.bruto_total == Decimal("2284.81")
    assert totals.anticipos == Decimal("1268.56")
    assert totals.retenciones == Decimal("229.38")
    assert totals.neto == Decimal("786.87")
