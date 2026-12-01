from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.db import IntegrityError, connection, transaction

from nomina.core import services
from nomina.core.models import NominaRecord
from nomina.core.services import save_nomina_verification


@pytest.mark.django_db
def test_save_nomina_verification_persists_audit_payloads(user_factory):
    user = user_factory("verification_audit")
    record = save_nomina_verification(
        user.id,
        date(2099, 4, 1),
        date(2099, 4, 30),
        Decimal("284"),
        Decimal("90"),
        Decimal("2284.81"),
        expected_simples=Decimal("280"),
        expected_agrupados=Decimal("91"),
        expected_bruto=Decimal("2280.00"),
        dist_bonus=Decimal("12.00"),
        propinas=Decimal("3.50"),
    )

    saved = NominaRecord.objects.get(id=record.id)

    assert saved.estado == "diferencias"
    assert saved.source == "telegram"
    assert saved.receipt_payload == {
        "simples": "284",
        "agrupados": "90",
        "bruto": "2284.81",
    }
    assert saved.expected_payload == {
        "simples": "280",
        "agrupados": "91",
        "bruto": "2280.00",
    }
    assert saved.diff_payload == {
        "simples": "-4",
        "agrupados": "1",
        "bruto": "-4.81",
    }


@pytest.mark.django_db
def test_save_nomina_verification_runs_create_inside_atomic_transaction(monkeypatch):
    observed = []

    def fake_create(**kwargs):
        observed.append(connection.in_atomic_block)
        return SimpleNamespace(**kwargs)

    monkeypatch.setattr(services.NominaRecord.objects, "create", fake_create)

    record = save_nomina_verification(
        1,
        date(2099, 4, 1),
        date(2099, 4, 30),
        Decimal("284"),
        Decimal("90"),
        Decimal("2284.81"),
    )

    assert record.tipo == "verificacion"
    assert observed == [True]


@pytest.mark.django_db
def test_nomina_record_rejects_duplicate_user_period_and_tipo(user_factory):
    user = user_factory("verification_unique")

    save_nomina_verification(
        user.id,
        date(2099, 5, 1),
        date(2099, 5, 31),
        Decimal("284"),
        Decimal("90"),
        Decimal("2284.81"),
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        save_nomina_verification(
            user.id,
            date(2099, 5, 1),
            date(2099, 5, 31),
            Decimal("280"),
            Decimal("91"),
            Decimal("2280.00"),
        )
