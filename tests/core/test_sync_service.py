from datetime import date
from decimal import Decimal

import pytest

from nomina.core.models import DailyRecord, WeeklyTarget
from nomina.core.services.email_parser import WeeklyEmailReport
from nomina.core.services import DiaInput, close_payroll_period, create_or_update
from nomina.core.services.sync import FliitsSyncService, validate_sync_credentials


@pytest.fixture(autouse=True)
def mock_sync_credentials(settings):
    settings.IMAP_HOST = "imap.example.com"
    settings.IMAP_USERNAME = "user@example.com"
    settings.IMAP_PASSWORD = "password"


def test_validate_sync_credentials_raises_on_missing_settings(settings):
    settings.IMAP_PASSWORD = ""
    with pytest.raises(
        ValueError, match="Missing required sync credentials in settings: IMAP_PASSWORD"
    ):
        validate_sync_credentials(settings)


def test_validate_sync_credentials_no_longer_requires_fliits_web_login(settings):
    settings.FLIITS_USERNAME = ""
    settings.FLIITS_PASSWORD = ""

    validate_sync_credentials(settings)


class DistanceSource:
    def __init__(self, tiers):
        self.tiers = tiers
        self.requested_range = None

    def fetch_distance_tiers(self, start, end):
        self.requested_range = (start, end)
        return self.tiers


class WeeklyReportSource(DistanceSource):
    def __init__(self, *, distance_tiers=None, target_tiers=None):
        super().__init__(distance_tiers or {})
        self.target_tiers = target_tiers or {}
        self.fetch_report_calls = 0

    def fetch_weekly_report(self, start, end):
        self.fetch_report_calls += 1
        self.requested_range = (start, end)
        return WeeklyEmailReport(
            distance_tiers=self.tiers, target_tiers=self.target_tiers
        )


def _spy_saves(monkeypatch):
    save_calls = []
    original_save = DailyRecord.save

    def spy_save(instance, *args, **kwargs):
        save_calls.append(instance.fecha)
        return original_save(instance, *args, **kwargs)

    monkeypatch.setattr(DailyRecord, "save", spy_save)
    return save_calls


def _day(total_pedidos, agrupados="0", propinas="0"):
    return DiaInput(
        total_pedidos=total_pedidos,
        agrupados=Decimal(agrupados),
        propinas=Decimal(propinas),
    )


@pytest.mark.django_db
def test_sync_places_weekly_tiers_on_last_stored_worked_day_of_the_week(
    user_factory,
):
    user = user_factory("sync_last_worked_day")
    week_start = date(2026, 3, 2)
    create_or_update(user.id, date(2026, 3, 3), _day(7))
    create_or_update(user.id, date(2026, 3, 5), _day(9, "2", "3.50"))
    create_or_update(user.id, date(2026, 3, 6), _day(0))

    summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=DistanceSource({week_start: (3, 2, 1)}),
        today=date(2026, 3, 8),
    ).sync(days=7)

    assert summary.updated_dates == [date(2026, 3, 5)]
    record = DailyRecord.objects.get(user=user, fecha=date(2026, 3, 5))
    assert (record.dist_t1, record.dist_t2, record.dist_t3) == (3, 2, 1)
    assert (record.total_pedidos, record.agrupados, record.propinas) == (
        9,
        Decimal("2"),
        Decimal("3.50"),
    )
    untouched = DailyRecord.objects.get(user=user, fecha=date(2026, 3, 3))
    assert (untouched.dist_t1, untouched.dist_t2, untouched.dist_t3) == (0, 0, 0)


@pytest.mark.django_db
def test_sync_requests_the_window_and_skips_locked_dates(user_factory, monkeypatch):
    user = user_factory("sync_catch_up")
    locked_day = date(2026, 3, 8)
    current_day = date(2026, 3, 10)
    close_payroll_period(user.id, locked_day, locked_day)
    # Report keys are week starts: the week of 2 March ends on the locked Sunday.
    distance_source = DistanceSource(
        {date(2026, 3, 2): (5, 5, 5), current_day: (3, 2, 1)}
    )
    save_calls = _spy_saves(monkeypatch)

    summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=distance_source,
        today=current_day,
    ).sync(days=3)

    assert distance_source.requested_range == (date(2026, 3, 8), current_day)
    assert summary.updated_dates == [current_day]
    assert summary.skipped_locked_dates == [locked_day]
    assert save_calls == [current_day]
    assert DailyRecord.objects.filter(user=user, fecha=locked_day).count() == 0
    updated = DailyRecord.objects.get(user=user, fecha=current_day)
    assert (updated.dist_t1, updated.dist_t2, updated.dist_t3) == (3, 2, 1)


@pytest.mark.django_db
def test_sync_updates_existing_record_tiers_with_individual_save(
    user_factory, monkeypatch
):
    user = user_factory("sync_update")
    target_day = date(2026, 3, 10)
    create_or_update(user.id, target_day, _day(5, "1", "2.00"))
    save_calls = _spy_saves(monkeypatch)

    summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=DistanceSource({target_day: (1, 0, 0)}),
        today=target_day,
    ).sync(days=1)

    assert summary.updated_dates == [target_day]
    assert save_calls == [target_day]
    assert DailyRecord.objects.filter(user=user, fecha=target_day).count() == 1
    record = DailyRecord.objects.get(user=user, fecha=target_day)
    assert (record.dist_t1, record.dist_t2, record.dist_t3) == (1, 0, 0)
    assert (record.total_pedidos, record.agrupados, record.propinas) == (
        5,
        Decimal("1"),
        Decimal("2.00"),
    )


@pytest.mark.django_db
def test_sync_missing_sources_do_not_create_or_count_records(user_factory):
    user = user_factory("sync_missing_sources")
    target_day = date(2026, 3, 10)

    summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=DistanceSource({}),
        today=target_day,
    ).sync(days=1)

    assert summary.updated_dates == []
    assert DailyRecord.objects.filter(user=user, fecha=target_day).count() == 0


@pytest.mark.django_db
def test_sync_can_create_a_record_backed_only_by_distance_tiers(user_factory):
    user = user_factory("sync_tier_only_create")
    target_day = date(2026, 3, 10)

    summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=DistanceSource({target_day: (4, 3, 2)}),
        today=target_day,
    ).sync(days=1)

    assert summary.updated_dates == [target_day]
    record = DailyRecord.objects.get(user=user, fecha=target_day)
    assert (record.total_pedidos, record.agrupados, record.simples) == (
        0,
        Decimal("0"),
        Decimal("0"),
    )
    assert record.propinas == Decimal("0")
    assert (record.dist_t1, record.dist_t2, record.dist_t3) == (4, 3, 2)


@pytest.mark.django_db
def test_sync_dry_run_reports_dates_without_saving(user_factory):
    user = user_factory("sync_dry_run_dates")
    target_day = date(2026, 3, 10)

    summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=DistanceSource({target_day: (4, 3, 2)}),
        today=target_day,
    ).sync(days=1, dry_run=True)

    assert summary.dry_run_dates == [target_day]
    assert summary.updated_dates == []
    assert DailyRecord.objects.filter(user=user, fecha=target_day).count() == 0


def test_sync_rejects_a_window_shorter_than_one_day():
    service = FliitsSyncService(
        user_id=1, distance_extractor=DistanceSource({}), today=date(2026, 3, 10)
    )

    with pytest.raises(ValueError, match="days must be at least 1"):
        service.sync(days=0)


@pytest.mark.django_db
def test_sync_creates_and_idempotently_updates_weekly_target_from_one_email_read(
    user_factory,
):
    user = user_factory("sync_weekly_target")
    week_start = date(2026, 7, 27)
    source = WeeklyReportSource(
        target_tiers={
            week_start: (
                (95, Decimal("100")),
                (110, Decimal("125")),
                (125, Decimal("150")),
            )
        }
    )
    service = FliitsSyncService(
        user_id=user.id,
        distance_extractor=source,
        today=date(2026, 8, 2),
    )

    first = service.sync(days=7)
    second = service.sync(days=7)

    assert source.fetch_report_calls == 2
    assert first.updated_target_weeks == [week_start]
    assert second.updated_target_weeks == [week_start]
    assert WeeklyTarget.objects.filter(user=user, semana_inicio=week_start).count() == 1
    target = WeeklyTarget.objects.get(user=user, semana_inicio=week_start)
    assert (
        target.tier1_pedidos,
        target.tier1_premio,
        target.tier2_pedidos,
        target.tier2_premio,
        target.tier3_pedidos,
        target.tier3_premio,
    ) == (95, Decimal("100"), 110, Decimal("125"), 125, Decimal("150"))


@pytest.mark.django_db
def test_sync_updates_an_existing_weekly_target_without_creating_a_duplicate(
    user_factory,
):
    user = user_factory("sync_existing_target")
    week_start = date(2026, 7, 27)
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=week_start,
        tier1_pedidos=90,
        tier1_premio=Decimal("90"),
        tier2_pedidos=105,
        tier2_premio=Decimal("110"),
        tier3_pedidos=120,
        tier3_premio=Decimal("130"),
    )
    tiers = ((95, Decimal("100")), (110, Decimal("125")), (125, Decimal("150")))

    summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=WeeklyReportSource(target_tiers={week_start: tiers}),
        today=date(2026, 8, 2),
    ).sync(days=7)

    assert summary.updated_target_weeks == [week_start]
    assert WeeklyTarget.objects.filter(user=user, semana_inicio=week_start).count() == 1
    target = WeeklyTarget.objects.get(user=user, semana_inicio=week_start)
    assert (target.tier1_pedidos, target.tier2_pedidos, target.tier3_pedidos) == (
        95,
        110,
        125,
    )


@pytest.mark.django_db
def test_sync_target_tiers_respect_dry_run_and_closed_periods(user_factory):
    user = user_factory("sync_target_guards")
    dry_week = date(2026, 7, 27)
    locked_week = date(2026, 7, 20)
    tiers = ((95, Decimal("100")), (110, Decimal("125")), (125, Decimal("150")))
    dry_source = WeeklyReportSource(target_tiers={dry_week: tiers})

    dry_summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=dry_source,
        today=date(2026, 8, 2),
    ).sync(days=7, dry_run=True)

    assert dry_summary.dry_run_target_weeks == [dry_week]
    assert (
        WeeklyTarget.objects.filter(user=user, semana_inicio=dry_week).exists() is False
    )

    close_payroll_period(user.id, locked_week, locked_week + date.resolution * 6)
    locked_summary = FliitsSyncService(
        user_id=user.id,
        distance_extractor=WeeklyReportSource(target_tiers={locked_week: tiers}),
        today=date(2026, 7, 26),
    ).sync(days=7)

    assert locked_summary.skipped_locked_target_weeks == [locked_week]
    assert (
        WeeklyTarget.objects.filter(user=user, semana_inicio=locked_week).exists()
        is False
    )
