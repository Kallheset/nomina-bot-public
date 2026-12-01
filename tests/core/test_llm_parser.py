from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from nomina.core.llm_parser import (
    SmartPasteParseError,
    SmartPasteValidationError,
    parse_smart_paste,
)


class FakeChatCompletions:
    def __init__(self, content: str):
        self.content = content
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))]
        )


class FakeOpenAIClient:
    def __init__(self, content: str):
        self.chat = SimpleNamespace(completions=FakeChatCompletions(content))


def test_parse_smart_paste_extracts_weekly_distance_tiers_and_base_pay_amounts():
    source_text = (
        "Semana 2026-05-04 FLiiTS distancia "
        "T1 18 base 1.25 T2 17 base 2.50 T3 3 base 3.75"
    )
    client = FakeOpenAIClient(
        """
        {
          "daily_records": [],
          "weekly_distance": {
            "week_date": "2026-05-04",
            "t1": 18,
            "t1_base_pay": "1.25",
            "t2": 17,
            "t2_base_pay": "2.50",
            "t3": 3,
            "t3_base_pay": "3.75"
          },
          "confidence": "medium",
          "source_notes": ["weekly distance tiers and base pay amounts present in source"]
        }
        """
    )

    payload = parse_smart_paste(source_text, client=client, model="test-model")

    assert payload.weekly_distance is not None
    assert payload.weekly_distance.week_date == date(2026, 5, 4)
    assert payload.weekly_distance.t1 == 18
    assert payload.weekly_distance.t1_base_pay == Decimal("1.25")
    assert payload.weekly_distance.t2 == 17
    assert payload.weekly_distance.t2_base_pay == Decimal("2.50")
    assert payload.weekly_distance.t3 == 3
    assert payload.weekly_distance.t3_base_pay == Decimal("3.75")
    assert payload.confidence == "medium"
    assert client.chat.completions.calls[0]["model"] == "test-model"


def test_parse_smart_paste_rejects_weekly_distance_without_base_pay_amounts():
    source_text = "Semana 2026-05-04 FLiiTS distancia T1 18 T2 17 T3 3"
    client = FakeOpenAIClient(
        """
        {
          "daily_records": [],
          "weekly_distance": {"week_date": "2026-05-04", "t1": 18, "t2": 17, "t3": 3},
          "confidence": "medium",
          "source_notes": ["weekly distance tiers present in source"]
        }
        """
    )

    with pytest.raises(SmartPasteValidationError, match="base_pay"):
        parse_smart_paste(source_text, client=client, model="test-model")


def test_parse_smart_paste_extracts_daily_earnings_table():
    source_text = "2026-05-06 total pedidos 20 agrupados 4 propinas 5.50"
    client = FakeOpenAIClient(
        """
        {
          "daily_records": [
            {"date": "2026-05-06", "total_pedidos": 20, "agrupados": "4", "propinas": "5.50"}
          ],
          "weekly_distance": null,
          "confidence": "high",
          "source_notes": []
        }
        """
    )

    payload = parse_smart_paste(source_text, client=client)

    assert len(payload.daily_records) == 1
    record = payload.daily_records[0]
    assert record.date == date(2026, 5, 6)
    assert record.total_pedidos == 20
    assert record.agrupados == Decimal("4")
    assert record.propinas == Decimal("5.50")
    assert payload.confidence == "high"


def test_parse_smart_paste_rejects_invalid_json():
    client = FakeOpenAIClient("not-json")

    with pytest.raises(SmartPasteParseError, match="valid JSON"):
        parse_smart_paste("2026-05-06 total pedidos 20", client=client)


def test_parse_smart_paste_accepts_inferred_daily_dates():
    client = FakeOpenAIClient(
        """
        {
          "daily_records": [
            {"date": "2026-05-07", "total_pedidos": 20, "agrupados": "4", "propinas": "5.50"}
          ],
          "weekly_distance": null,
          "confidence": "high",
          "source_notes": []
        }
        """
    )

    payload = parse_smart_paste(
        "2026-05-06 total pedidos 20 y mañana total pedidos 20",
        client=client,
    )

    assert payload.daily_records[0].date == date(2026, 5, 7)


def test_parse_smart_paste_rejects_low_confidence_payloads():
    client = FakeOpenAIClient(
        """
        {
          "daily_records": [
            {"date": "2026-05-06", "total_pedidos": 20, "agrupados": "4", "propinas": "5.50"}
          ],
          "weekly_distance": null,
          "confidence": "low",
          "source_notes": ["model is unsure"]
        }
        """
    )

    with pytest.raises(SmartPasteValidationError, match="low confidence"):
        parse_smart_paste("2026-05-06 total pedidos 20", client=client)


def test_parse_smart_paste_rejects_grouped_orders_that_exceed_total_math():
    client = FakeOpenAIClient(
        """
        {
          "daily_records": [
            {"date": "2026-05-06", "total_pedidos": 6, "agrupados": "4", "propinas": "0"}
          ],
          "weekly_distance": null,
          "confidence": "high",
          "source_notes": []
        }
        """
    )

    with pytest.raises(SmartPasteValidationError, match="too high"):
        parse_smart_paste("2026-05-06 total pedidos 6 agrupados 4", client=client)
