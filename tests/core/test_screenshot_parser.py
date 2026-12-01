import base64
import io
import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PIL import Image

from nomina.core import llm_parser
from nomina.core.llm_parser import (
    SmartPasteParseError,
    SmartPasteValidationError,
    parse_metrics_screenshot,
    resolve_screenshot_date,
)


def _image_bytes(width, height, fmt="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "black").save(buffer, format=fmt)
    return buffer.getvalue()


def _sent_image(client):
    user = client.calls[0]["messages"][1]
    url = next(p for p in user["content"] if p["type"] == "image_url")["image_url"][
        "url"
    ]
    header, encoded = url.split(",", 1)
    return header, base64.b64decode(encoded)


PNG_BYTES = _image_bytes(40, 80)
TODAY = date(2026, 11, 30)


class FakeVisionClient:
    """OpenAI-compatible stub that records the request and returns fixed JSON."""

    def __init__(self, content):
        self.content = content if isinstance(content, str) else json.dumps(content)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _payload(days, confidence="high"):
    return {"days": days, "confidence": confidence, "source_notes": []}


SCREENSHOT_DAYS = [
    {"day": 29, "month": 11, "total_pedidos": 26, "agrupados": "5", "propinas": "3.07"},
    {"day": 28, "month": 11, "total_pedidos": 21, "agrupados": "3", "propinas": "6.47"},
]


@pytest.fixture(autouse=True)
def vision_model(settings):
    settings.LLM_VISION_MODEL = "qwen2.5vl:7b"
    settings.LLM_TIMEOUT_SECONDS = 45


def test_parse_metrics_screenshot_returns_complete_days_with_resolved_dates():
    client = FakeVisionClient(_payload(SCREENSHOT_DAYS))

    payload = parse_metrics_screenshot(
        PNG_BYTES, "image/png", today=TODAY, client=client
    )

    assert [
        (r.date, r.total_pedidos, r.agrupados, r.propinas)
        for r in payload.daily_records
    ] == [
        (date(2026, 11, 29), 26, Decimal("5"), Decimal("3.07")),
        (date(2026, 11, 28), 21, Decimal("3"), Decimal("6.47")),
    ]
    assert payload.weekly_distance is None
    assert payload.confidence == "high"


def test_parse_metrics_screenshot_sends_the_image_to_the_vision_model():
    client = FakeVisionClient(_payload(SCREENSHOT_DAYS))

    parse_metrics_screenshot(PNG_BYTES, "image/png", today=TODAY, client=client)

    (call,) = client.calls
    assert call["model"] == "qwen2.5vl:7b"
    # LM Studio only accepts json_schema or text; OpenAI and Ollama accept it too.
    response_format = call["response_format"]
    assert response_format["type"] == "json_schema"
    schema = response_format["json_schema"]["schema"]
    assert schema["required"] == ["days", "confidence", "source_notes"]
    day_schema = schema["properties"]["days"]["items"]
    assert day_schema["required"] == [
        "day",
        "month",
        "total_pedidos",
        "agrupados",
        "propinas",
    ]
    system, user = call["messages"]
    assert system["role"] == "system"
    assert "partially hidden" in system["content"]
    image_part = next(p for p in user["content"] if p["type"] == "image_url")
    expected = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
    assert image_part["image_url"]["url"] == expected


def test_parse_metrics_screenshot_accepts_comma_decimals_and_euro_sign():
    days = [
        {
            "day": 29,
            "month": 11,
            "total_pedidos": 26,
            "agrupados": "5",
            "propinas": "3,07 €",
        }
    ]
    client = FakeVisionClient(_payload(days))

    payload = parse_metrics_screenshot(
        PNG_BYTES, "image/png", today=TODAY, client=client
    )

    assert payload.daily_records[0].propinas == Decimal("3.07")


def test_parse_metrics_screenshot_downscales_tall_screenshots_keeping_aspect(
    settings,
):
    settings.LLM_VISION_MAX_SIDE = 1024
    client = FakeVisionClient(_payload(SCREENSHOT_DAYS))

    parse_metrics_screenshot(
        _image_bytes(921, 2048, fmt="JPEG"), "image/jpeg", today=TODAY, client=client
    )

    header, sent = _sent_image(client)
    assert header == "data:image/png;base64"
    assert Image.open(io.BytesIO(sent)).size == (460, 1024)


def test_parse_metrics_screenshot_sends_small_images_unchanged(settings):
    settings.LLM_VISION_MAX_SIDE = 1024
    client = FakeVisionClient(_payload(SCREENSHOT_DAYS))

    parse_metrics_screenshot(PNG_BYTES, "image/png", today=TODAY, client=client)

    assert _sent_image(client) == ("data:image/png;base64", PNG_BYTES)


def test_parse_metrics_screenshot_rejects_bytes_that_are_not_an_image():
    client = FakeVisionClient(_payload(SCREENSHOT_DAYS))

    with pytest.raises(SmartPasteValidationError, match="not a readable image"):
        parse_metrics_screenshot(
            b"\x89PNG-not-really", "image/png", today=TODAY, client=client
        )

    assert client.calls == []


@pytest.mark.parametrize(
    ("day", "month", "today", "expected"),
    [
        (29, 11, date(2026, 11, 30), date(2026, 11, 29)),
        (30, 11, date(2026, 11, 30), date(2026, 11, 30)),
        (31, 12, date(2027, 1, 2), date(2026, 12, 31)),
    ],
)
def test_resolve_screenshot_date_uses_most_recent_non_future_date(
    day, month, today, expected
):
    assert resolve_screenshot_date(day, month, today) == expected


def test_resolve_screenshot_date_rejects_impossible_calendar_days():
    with pytest.raises(SmartPasteValidationError, match="31/11"):
        resolve_screenshot_date(31, 11, TODAY)


@pytest.mark.parametrize(
    ("content", "error", "match"),
    [
        (
            _payload(SCREENSHOT_DAYS, confidence="low"),
            SmartPasteValidationError,
            "low confidence",
        ),
        (_payload([]), SmartPasteValidationError, "at least one complete day"),
        (
            _payload(
                [
                    {
                        "day": 29,
                        "month": 11,
                        "total_pedidos": 26,
                        "agrupados": "14",
                        "propinas": "0",
                    }
                ]
            ),
            SmartPasteValidationError,
            "grouped orders",
        ),
        (
            _payload([SCREENSHOT_DAYS[0], SCREENSHOT_DAYS[0]]),
            SmartPasteValidationError,
            "repeated",
        ),
        ("not json", SmartPasteParseError, "valid JSON"),
    ],
)
def test_parse_metrics_screenshot_rejects_untrustworthy_output(content, error, match):
    client = FakeVisionClient(content)

    with pytest.raises(error, match=match):
        parse_metrics_screenshot(PNG_BYTES, "image/png", today=TODAY, client=client)


@pytest.mark.parametrize(
    ("image", "mime_type", "match"),
    [
        (b"", "image/png", "empty"),
        (PNG_BYTES, "application/pdf", "Unsupported image type"),
        (b"x" * (llm_parser.MAX_SCREENSHOT_BYTES + 1), "image/jpeg", "too large"),
    ],
    ids=["empty", "unsupported-type", "too-large"],
)
def test_parse_metrics_screenshot_rejects_bad_images_before_calling_the_model(
    image, mime_type, match
):
    client = FakeVisionClient(_payload(SCREENSHOT_DAYS))

    with pytest.raises(SmartPasteValidationError, match=match):
        parse_metrics_screenshot(image, mime_type, today=TODAY, client=client)

    assert client.calls == []


def test_parse_metrics_screenshot_requires_a_configured_vision_model(settings):
    settings.LLM_VISION_MODEL = ""
    client = FakeVisionClient(_payload(SCREENSHOT_DAYS))

    with pytest.raises(SmartPasteValidationError, match="LLM_VISION_MODEL"):
        parse_metrics_screenshot(PNG_BYTES, "image/png", today=TODAY, client=client)

    assert client.calls == []
