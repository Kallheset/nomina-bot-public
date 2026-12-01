from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.db import transaction

from nomina.core.models import NominaRecord

from .math import verificar_nomina

__all__ = [
    "NominaRecord",
    "save_nomina_verification",
    "verificar_nomina",
    "_decimal_payload",
]


def _decimal_payload(**values: Decimal) -> dict[str, str]:
    return {key: str(value) for key, value in values.items()}


@transaction.atomic
def save_nomina_verification(
    user_id: int,
    periodo_inicio: date,
    periodo_fin: date,
    simples: Decimal,
    agrupados: Decimal,
    bruto: Decimal,
    *,
    expected_simples: Decimal | None = None,
    expected_agrupados: Decimal | None = None,
    expected_bruto: Decimal | None = None,
    dist_bonus: Decimal = Decimal("0"),
    propinas: Decimal = Decimal("0"),
    source: str = "telegram",
) -> NominaRecord:
    receipt_payload = _decimal_payload(
        simples=simples, agrupados=agrupados, bruto=bruto
    )
    expected_payload = None
    diff_payload = None
    estado = "registrada"
    if (
        expected_simples is not None
        and expected_agrupados is not None
        and expected_bruto is not None
    ):
        expected_payload = _decimal_payload(
            simples=expected_simples, agrupados=expected_agrupados, bruto=expected_bruto
        )
        diff_payload = _decimal_payload(
            simples=expected_simples - simples,
            agrupados=expected_agrupados - agrupados,
            bruto=expected_bruto - bruto,
        )
        result = verificar_nomina(
            expected_simples,
            expected_agrupados,
            expected_bruto,
            simples,
            agrupados,
            bruto,
        )
        estado = "ok" if result["ok"] else "diferencias"

    return NominaRecord.objects.create(
        user_id=user_id,
        periodo_inicio=periodo_inicio,
        periodo_fin=periodo_fin,
        tipo="verificacion",
        estado=estado,
        source=source,
        simples=simples,
        agrupados=agrupados,
        bruto=bruto,
        dist_bonus=dist_bonus,
        propinas=propinas,
        receipt_payload=receipt_payload,
        expected_payload=expected_payload,
        diff_payload=diff_payload,
    )
