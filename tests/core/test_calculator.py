from decimal import Decimal

from nomina.core.services import (
    calcular_bruto,
    calcular_dist_bonus,
    calcular_reto_semanal,
    calcular_simples,
    verificar_nomina,
)


def test_simples_abril():
    # Nómina real abril 2026: 284 simples, 90 agrupados, total ~464
    assert calcular_simples(total=464, agrupados=Decimal("90")) == Decimal("284")


def test_bruto_anticipo_1():
    # Anticipo 1–5 abr: 73 simples, 12.5 agrupados, bruto = 482.33 €
    bruto = calcular_bruto(
        simples=Decimal("73"),
        agrupados=Decimal("12.5"),
        dist_bonus=Decimal("79"),
        reto_semanal=Decimal("150"),
        propinas=Decimal("37.78"),
        vehiculo=Decimal("0"),
        ajuste_minimo=Decimal("0"),
    )
    assert bruto == Decimal("482.33")


def test_reto_nivel_110():
    tier, premio = calcular_reto_semanal(realizados=115)
    assert tier == 110
    assert premio == Decimal("150.00")


def test_reto_nivel_90():
    tier, premio = calcular_reto_semanal(realizados=95)
    assert tier == 90
    assert premio == Decimal("100.00")


def test_reto_no_alcanzado():
    tier, premio = calcular_reto_semanal(realizados=80)
    assert tier is None
    assert premio == Decimal("0")


def test_dist_bonus():
    # 64×1 + 86×2 + 27×3 = 64 + 172 + 81 = 317 € (nómina real abril)
    bonus = calcular_dist_bonus(t1=64, t2=86, t3=27)
    assert bonus == Decimal("317.00")


def test_verificar_nomina_ok():
    resultado = verificar_nomina(
        simples_real=Decimal("284"),
        agrupados_real=Decimal("90"),
        bruto_real=Decimal("2284.81"),
        simples_nomina=Decimal("284"),
        agrupados_nomina=Decimal("90"),
        bruto_nomina=Decimal("2284.81"),
    )
    assert resultado["ok"] is True


def test_verificar_nomina_diff():
    resultado = verificar_nomina(
        simples_real=Decimal("290"),
        agrupados_real=Decimal("90"),
        bruto_real=Decimal("2284.81"),
        simples_nomina=Decimal("284"),
        agrupados_nomina=Decimal("90"),
        bruto_nomina=Decimal("2284.81"),
    )
    assert resultado["ok"] is False
    assert resultado["diferencias"]["simples"] == Decimal("6")
