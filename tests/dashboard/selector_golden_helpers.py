from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from django.db import models


def serialize_selector_output(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if is_dataclass(value):
        return serialize_selector_output(asdict(value))
    if isinstance(value, models.Model):
        return _serialize_model(value)
    if isinstance(value, dict):
        return {key: serialize_selector_output(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [serialize_selector_output(item) for item in value]
    return value


def _serialize_model(value: models.Model) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for field in value._meta.concrete_fields:
        if field.primary_key:
            continue
        key = field.attname
        payload[key] = serialize_selector_output(getattr(value, key))
    return payload
