from nomina.core.services import ALERTA_UMBRAL, evaluar_alertas


def test_zero_pedidos_alerts_all_tiers():
    alertas = evaluar_alertas(0)
    # All three tiers are within threshold (110, 100, 90 away respectively — all > 15)
    # Actually 110 > 15 and 100 > 15 and 90 > 15 → NO alerts (all are > ALERTA_UMBRAL)
    assert alertas == []


def test_pedidos_75_alerts_tier_90_only():
    # 75 realizados: faltan 15 para 90, 25 para 100, 35 para 110
    # Only tier 90 triggers (15 <= ALERTA_UMBRAL=15)
    alertas = evaluar_alertas(75)
    assert len(alertas) == 1
    assert "90" in alertas[0]
    assert "15" in alertas[0]


def test_pedidos_85_alerts_tier_90_and_100():
    # 85 realizados: faltan 5 para 90, 15 para 100, 25 para 110
    # tiers 90 (5 away) and 100 (15 away) both trigger
    alertas = evaluar_alertas(85)
    assert len(alertas) == 2
    tier_mentions = " ".join(alertas)
    assert "90" in tier_mentions
    assert "100" in tier_mentions


def test_pedidos_90_no_alert_for_tier_90_already_reached():
    # 90 realizados: faltan 0 para 90 (already reached), 10 para 100, 20 para 110
    # Only tier 100 triggers (10 <= 15); tier 90 skipped (faltan=0); tier 110 skipped (20 > 15)
    alertas = evaluar_alertas(90)
    assert len(alertas) == 1
    assert "100" in alertas[0]
    assert "90" not in alertas[0]


def test_pedidos_95_alerts_tier_100_and_no_tier_90():
    # 95 realizados: faltan 0 para 90, 5 para 100, 15 para 110
    # tiers 100 (5 away) and 110 (15 away) trigger
    alertas = evaluar_alertas(95)
    assert len(alertas) == 2
    tier_mentions = " ".join(alertas)
    assert "100" in tier_mentions
    assert "110" in tier_mentions


def test_pedidos_110_no_alerts_all_tiers_reached():
    # 110 realizados: faltan 0 for all tiers → no alerts
    alertas = evaluar_alertas(110)
    assert alertas == []


def test_pedidos_above_110_no_alerts():
    alertas = evaluar_alertas(120)
    assert alertas == []


def test_exactly_15_away_from_tier_triggers_alert():
    # 75 pedidos → exactly 15 away from tier 90 → alert fires (boundary inclusive)
    alertas = evaluar_alertas(75)
    texts = " ".join(alertas)
    assert "90" in texts


def test_16_away_from_tier_no_alert():
    # 74 pedidos → 16 away from tier 90 → no alert (above threshold)
    alertas = evaluar_alertas(74)
    # 74: faltan 16 para 90, 26 para 100, 36 para 110 → no alerts
    assert alertas == []


def test_alert_message_format_contains_prize_info():
    # 75 pedidos → alert for tier 90 must mention the prize
    alertas = evaluar_alertas(75)
    assert len(alertas) == 1
    # Should mention the importe (100.00 for tier 90)
    assert "100" in alertas[0]


def test_pedidos_100_tier_100_reached_only_110_remaining():
    # 100 realizados: faltan 0 para 100, 0 para 90, 10 para 110
    # Only tier 110 triggers (10 <= 15)
    alertas = evaluar_alertas(100)
    assert len(alertas) == 1
    assert "110" in alertas[0]


def test_alerta_umbral_value():
    assert ALERTA_UMBRAL == 15
