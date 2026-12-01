from decimal import Decimal

from nomina.core.services import verificar_nomina as comparar_nomina

# Real April 2026 payroll constants (from test_calculator.py)
SIMPLES_ABRIL = Decimal("284")
AGRUPADOS_ABRIL = Decimal("90")
BRUTO_ABRIL = Decimal("2284.81")


def test_all_match_returns_ok_true():
    result = comparar_nomina(
        simples_real=SIMPLES_ABRIL,
        agrupados_real=AGRUPADOS_ABRIL,
        bruto_real=BRUTO_ABRIL,
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
    )
    assert result["ok"] is True
    assert result["diferencias"]["simples"] == Decimal("0")
    assert result["diferencias"]["agrupados"] == Decimal("0")
    assert result["diferencias"]["bruto"] == Decimal("0")


def test_simples_mismatch_returns_ok_false():
    result = comparar_nomina(
        simples_real=Decimal("290"),
        agrupados_real=AGRUPADOS_ABRIL,
        bruto_real=BRUTO_ABRIL,
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
    )
    assert result["ok"] is False
    assert result["diferencias"]["simples"] == Decimal("6")
    assert result["diferencias"]["agrupados"] == Decimal("0")


def test_agrupados_mismatch_returns_ok_false():
    result = comparar_nomina(
        simples_real=SIMPLES_ABRIL,
        agrupados_real=Decimal("95"),
        bruto_real=BRUTO_ABRIL,
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
    )
    assert result["ok"] is False
    assert result["diferencias"]["agrupados"] == Decimal("5")
    assert result["diferencias"]["simples"] == Decimal("0")


def test_bruto_mismatch_returns_ok_false():
    result = comparar_nomina(
        simples_real=SIMPLES_ABRIL,
        agrupados_real=AGRUPADOS_ABRIL,
        bruto_real=Decimal("2300.00"),
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
    )
    assert result["ok"] is False
    assert result["diferencias"]["bruto"] == Decimal("2300.00") - BRUTO_ABRIL


def test_small_rounding_diff_within_tolerance_is_ok():
    # Default tolerance is 0.05; a diff of 0.05 should still be ok
    result = comparar_nomina(
        simples_real=SIMPLES_ABRIL,
        agrupados_real=AGRUPADOS_ABRIL,
        bruto_real=BRUTO_ABRIL + Decimal("0.05"),
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
    )
    assert result["ok"] is True


def test_diff_just_above_tolerance_is_not_ok():
    result = comparar_nomina(
        simples_real=SIMPLES_ABRIL,
        agrupados_real=AGRUPADOS_ABRIL,
        bruto_real=BRUTO_ABRIL + Decimal("0.06"),
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
    )
    assert result["ok"] is False


def test_multiple_mismatches_returns_ok_false():
    result = comparar_nomina(
        simples_real=Decimal("290"),
        agrupados_real=Decimal("95"),
        bruto_real=Decimal("2300.00"),
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
    )
    assert result["ok"] is False
    assert result["diferencias"]["simples"] == Decimal("6")
    assert result["diferencias"]["agrupados"] == Decimal("5")
    assert result["diferencias"]["bruto"] == Decimal("2300.00") - BRUTO_ABRIL


def test_negative_diff_simples_mismatch():
    # nomina has MORE simples than real → negative diff, still not ok
    result = comparar_nomina(
        simples_real=Decimal("280"),
        agrupados_real=AGRUPADOS_ABRIL,
        bruto_real=BRUTO_ABRIL,
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
    )
    assert result["ok"] is False
    assert result["diferencias"]["simples"] == Decimal("-4")


def test_custom_tolerancia_respected():
    # With tolerancia=1.00, a diff of 0.50 on bruto should be ok
    result = comparar_nomina(
        simples_real=SIMPLES_ABRIL,
        agrupados_real=AGRUPADOS_ABRIL,
        bruto_real=BRUTO_ABRIL + Decimal("0.50"),
        simples_nomina=SIMPLES_ABRIL,
        agrupados_nomina=AGRUPADOS_ABRIL,
        bruto_nomina=BRUTO_ABRIL,
        tolerancia=Decimal("1.00"),
    )
    assert result["ok"] is True


def test_zero_values_all_match():
    result = comparar_nomina(
        simples_real=Decimal("0"),
        agrupados_real=Decimal("0"),
        bruto_real=Decimal("0"),
        simples_nomina=Decimal("0"),
        agrupados_nomina=Decimal("0"),
        bruto_nomina=Decimal("0"),
    )
    assert result["ok"] is True
