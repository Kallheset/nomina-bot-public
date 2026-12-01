import os
from datetime import date
from decimal import Decimal
from itertools import count

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_django_cache_between_tests():
    cache.clear()
    yield
    cache.clear()


os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault(
    "DATABASE_URL", "postgresql://user:pass@localhost:5435/nomina_bot"
)
os.environ.setdefault("WEBHOOK_URL", "https://test.example.com")
os.environ.setdefault("SECRET_TOKEN", "test-secret")

from nomina.core.services import DiaInput, create_or_update, get_or_create_user  # noqa: E402

_telegram_ids = count(900_000)


@pytest.fixture
def user_factory(db):
    def make_user(username: str = "test_user", telegram_id: int | None = None):
        return get_or_create_user(
            telegram_id if telegram_id is not None else next(_telegram_ids),
            username,
        )

    return make_user


@pytest.fixture
def daily_record_factory(user_factory):
    def make_daily_record(
        *,
        user=None,
        fecha: date = date(2099, 1, 1),
        total_pedidos: int = 10,
        agrupados: Decimal = Decimal("2"),
        propinas: Decimal = Decimal("0"),
        dist_t1: int = 0,
        dist_t2: int = 0,
        dist_t3: int = 0,
    ):
        user = user or user_factory()
        record = create_or_update(
            user.id,
            fecha,
            DiaInput(
                total_pedidos=total_pedidos,
                agrupados=agrupados,
                propinas=propinas,
                dist_t1=dist_t1,
                dist_t2=dist_t2,
                dist_t3=dist_t3,
            ),
        )
        return user, record

    return make_daily_record
