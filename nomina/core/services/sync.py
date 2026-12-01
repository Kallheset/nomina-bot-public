from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol

from nomina.core.models import DailyRecord
from nomina.core.services.records import is_date_locked
from nomina.core.services.targets import save_weekly_target
from nomina.core.services.types import PeriodLockedError


def validate_sync_credentials(settings=None) -> None:
    """Validate required IMAP environment credentials."""
    if settings is None:
        from django.conf import settings as django_settings

        settings = django_settings

    required_vars = [
        "IMAP_HOST",
        "IMAP_USERNAME",
        "IMAP_PASSWORD",
    ]
    missing = [var for var in required_vars if not getattr(settings, var, None)]
    if missing:
        raise ValueError(
            f"Missing required sync credentials in settings: {', '.join(missing)}"
        )


class DistanceTierSource(Protocol):
    def fetch_distance_tiers(
        self, start: date, end: date
    ) -> dict[date, tuple[int, int, int]]: ...


@dataclass
class SyncSummary:
    updated_dates: list[date] = field(default_factory=list)
    skipped_locked_dates: list[date] = field(default_factory=list)
    dry_run_dates: list[date] = field(default_factory=list)
    updated_target_weeks: list[date] = field(default_factory=list)
    skipped_locked_target_weeks: list[date] = field(default_factory=list)
    dry_run_target_weeks: list[date] = field(default_factory=list)


class FliitsSyncService:
    """Apply FLiiTS weekly email reports to lock-aware daily records.

    Order counts come from records already stored (manual or bot entry); the
    FLiiTS web metrics page no longer exists, so email is the only source.
    """

    def __init__(
        self,
        *,
        user_id: int,
        distance_extractor: DistanceTierSource,
        today: date | None = None,
    ):
        self.user_id = user_id
        self.distance_extractor = distance_extractor
        self.today = today

    def sync(self, *, days: int = 14, dry_run: bool = False) -> SyncSummary:
        if days < 1:
            raise ValueError("days must be at least 1")
        validate_sync_credentials()

        end = self.today or date.today()
        start = end - timedelta(days=days - 1)
        fetch_report = getattr(self.distance_extractor, "fetch_weekly_report", None)
        if fetch_report is not None:
            weekly_report = fetch_report(start, end)
            raw_tiers = weekly_report.distance_tiers
            target_tiers = weekly_report.target_tiers
        else:
            raw_tiers = self.distance_extractor.fetch_distance_tiers(start, end)
            target_tiers = {}
        tiers_by_date = self._map_weekly_tiers_to_worked_days(end, raw_tiers)
        summary = SyncSummary()

        for week_start, tiers in sorted(target_tiers.items()):
            if is_date_locked(self.user_id, week_start):
                summary.skipped_locked_target_weeks.append(week_start)
                continue
            if dry_run:
                summary.dry_run_target_weeks.append(week_start)
                continue
            try:
                save_weekly_target(
                    user_id=self.user_id,
                    semana_inicio=week_start,
                    tier1_pedidos=tiers[0][0],
                    tier2_pedidos=tiers[1][0],
                    tier3_pedidos=tiers[2][0],
                    tier1_premio=tiers[0][1],
                    tier2_premio=tiers[1][1],
                    tier3_premio=tiers[2][1],
                )
            except PeriodLockedError:
                summary.skipped_locked_target_weeks.append(week_start)
                continue
            summary.updated_target_weeks.append(week_start)

        for offset in range(days):
            record_date = start + timedelta(days=offset)
            tiers = tiers_by_date.get(record_date)
            if tiers is None:
                continue
            if is_date_locked(self.user_id, record_date):
                summary.skipped_locked_dates.append(record_date)
                continue
            if dry_run:
                summary.dry_run_dates.append(record_date)
                continue

            self._save_tiers(record_date, tiers)
            summary.updated_dates.append(record_date)

        return summary

    def _map_weekly_tiers_to_worked_days(
        self,
        end: date,
        raw_tiers: dict[date, tuple[int, int, int]],
    ) -> dict[date, tuple[int, int, int]]:
        mapped_tiers: dict[date, tuple[int, int, int]] = {}
        for week_start, tiers in raw_tiers.items():
            week_end = week_start + timedelta(days=6)
            last_worked = (
                DailyRecord.objects.filter(
                    user_id=self.user_id,
                    fecha__range=(week_start, week_end),
                    total_pedidos__gt=0,
                )
                .order_by("-fecha")
                .values_list("fecha", flat=True)
                .first()
            )
            target_date = last_worked or min(week_end, end)
            mapped_tiers[target_date] = tiers
        return mapped_tiers

    def _save_tiers(self, record_date: date, tiers: tuple[int, int, int]) -> None:
        record = DailyRecord.objects.filter(
            user_id=self.user_id, fecha=record_date
        ).first()
        if record is None:
            record = DailyRecord(
                user_id=self.user_id,
                fecha=record_date,
                total_pedidos=0,
                agrupados=Decimal("0"),
                simples=Decimal("0"),
                propinas=Decimal("0"),
            )

        record.dist_t1, record.dist_t2, record.dist_t3 = tiers
        record.save()
