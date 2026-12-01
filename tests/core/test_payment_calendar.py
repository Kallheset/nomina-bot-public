from datetime import date

from nomina.core.payment_calendar import (
    get_current_entry,
    get_next_anticipo,
    get_next_nomina,
    get_next_payment,
)

_IN_CALENDAR = date(2026, 5, 10)  # dentro del período 2026-05-04 → 05-17
_PAST_ALL = date(2099, 1, 1)  # después de todas las entradas
_BEFORE_ALL = date(2025, 1, 1)  # antes del primer entry


# ── get_next_payment ──────────────────────────────────────────────────────────


def test_get_next_payment_returns_entry_for_known_date():
    entry = get_next_payment(_IN_CALENDAR)
    assert entry is not None
    assert entry.payment_date == date(2026, 5, 21)


def test_get_next_payment_returns_none_after_last_entry():
    assert get_next_payment(_PAST_ALL) is None


def test_get_next_payment_returns_first_entry_before_calendar():
    entry = get_next_payment(_BEFORE_ALL)
    assert entry is not None
    assert entry.payment_date == date(2025, 12, 4)


# ── get_next_anticipo ─────────────────────────────────────────────────────────


def test_get_next_anticipo_skips_nomina_only_entries():
    # 2026-05-10: el siguiente anticipo es el 2026-05-21 (anticipo_start=05-04)
    entry = get_next_anticipo(_IN_CALENDAR)
    assert entry is not None
    assert entry.anticipo_start is not None
    assert entry.payment_date == date(2026, 5, 21)


def test_get_next_anticipo_returns_none_after_last_entry():
    assert get_next_anticipo(_PAST_ALL) is None


# ── get_next_nomina ───────────────────────────────────────────────────────────


def test_get_next_nomina_skips_anticipo_only_entries():
    # 2026-05-10: el siguiente pago con nómina es 2026-06-04 (nomina_start=05-18)
    entry = get_next_nomina(_IN_CALENDAR)
    assert entry is not None
    assert entry.nomina_start is not None
    assert entry.payment_date == date(2026, 6, 4)


def test_get_next_nomina_returns_none_after_last_entry():
    assert get_next_nomina(_PAST_ALL) is None


# ── get_current_entry ─────────────────────────────────────────────────────────


def test_get_current_entry_returns_period_that_contains_date():
    entry = get_current_entry(_IN_CALENDAR)
    assert entry is not None
    assert entry.period_start <= _IN_CALENDAR <= entry.period_end


def test_get_current_entry_returns_none_for_date_outside_all_periods():
    assert get_current_entry(_BEFORE_ALL) is None


def test_get_current_entry_returns_none_after_last_period():
    assert get_current_entry(_PAST_ALL) is None


# ── payment_type property ─────────────────────────────────────────────────────


def test_payment_type_anticipo_only():
    entry = get_next_anticipo(date(2026, 5, 21))
    assert entry.payment_type == "anticipo"


def test_payment_type_nomina_only():
    entry = get_next_nomina(date(2026, 6, 4))
    assert entry.payment_type == "nomina"


def test_payment_type_mixed():
    # 2026-04-09 es mixed: nomina_start + anticipo_start ambos presentes
    entry = get_next_payment(date(2026, 4, 9))
    assert entry is not None
    assert entry.payment_type == "mixed"


# ── official FLiiTS calendar: Dec 2026 and 2027 ──────────────────────────────


def test_november_2026_second_half_is_paid_by_the_december_10_nomina():
    from nomina.core.payment_calendar import PAYMENT_CALENDAR

    entry = get_next_payment(date(2026, 11, 20))

    assert entry.payment_date == date(2026, 12, 10)
    assert entry.payment_type == "nomina"
    assert (entry.period_start, entry.period_end) == (
        date(2026, 11, 16),
        date(2026, 11, 30),
    )
    assert date(2026, 12, 3) not in {e.payment_date for e in PAYMENT_CALENDAR}
    assert get_current_entry(date(2026, 11, 30)).payment_date == date(2026, 12, 10)


def test_december_2026_nomina_is_paid_on_january_7_2027():
    entry = get_next_nomina(date(2026, 12, 28))

    assert entry.payment_date == date(2027, 1, 7)
    assert (entry.nomina_start, entry.nomina_end) == (
        date(2026, 12, 28),
        date(2026, 12, 31),
    )


def test_2027_dates_resolve_to_their_payment():
    june = get_current_entry(date(2027, 6, 20))
    assert june.payment_date == date(2027, 7, 1)
    assert (june.anticipo_start, june.anticipo_end) == (
        date(2027, 6, 14),
        date(2027, 6, 27),
    )

    # "Entre el 2 y el 6": the latest day of the range is used as payment date.
    january = get_current_entry(date(2027, 1, 28))
    assert january.payment_date == date(2027, 2, 6)
    assert january.payment_type == "nomina"

    november = get_current_entry(date(2027, 11, 20))
    assert november.payment_date == date(2027, 12, 7)
    assert (november.nomina_start, november.nomina_end) == (
        date(2027, 11, 15),
        date(2027, 11, 30),
    )

    last = get_current_entry(date(2027, 12, 31))
    assert last.payment_date == date(2028, 1, 6)


def test_april_2027_nomina_and_early_may_anticipo_share_one_payment():
    entry = get_current_entry(date(2027, 5, 1))

    assert entry.payment_date == date(2027, 5, 6)
    assert entry.payment_type == "mixed"
    assert (entry.nomina_start, entry.nomina_end) == (
        date(2027, 4, 19),
        date(2027, 4, 30),
    )
    assert (entry.anticipo_start, entry.anticipo_end) == (
        date(2027, 5, 1),
        date(2027, 5, 2),
    )


def test_calendar_periods_are_contiguous_and_split_into_nomina_and_anticipo():
    from datetime import timedelta

    from nomina.core.payment_calendar import PAYMENT_CALENDAR

    payment_dates = [e.payment_date for e in PAYMENT_CALENDAR]
    assert payment_dates == sorted(payment_dates)
    assert len(set(payment_dates)) == len(payment_dates)
    for previous, current in zip(PAYMENT_CALENDAR, PAYMENT_CALENDAR[1:]):
        assert current.period_start == previous.period_end + timedelta(days=1), current
    for entry in PAYMENT_CALENDAR:
        assert entry.payment_date > entry.period_end, entry
        parts = sorted(
            (start, end)
            for start, end in (
                (entry.nomina_start, entry.nomina_end),
                (entry.anticipo_start, entry.anticipo_end),
            )
            if start
        )
        assert parts[0][0] == entry.period_start, entry
        assert parts[-1][1] == entry.period_end, entry
        if len(parts) == 2:
            assert parts[1][0] == parts[0][1] + timedelta(days=1), entry
