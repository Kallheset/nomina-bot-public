from datetime import date
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from nomina.core.services.sync import SyncSummary


def test_sync_command_forwards_days_and_reports_daily_and_target_counts(capsys):
    summary = SyncSummary(
        dry_run_dates=[date(2026, 3, 10)],
        updated_target_weeks=[date(2026, 3, 2)],
        skipped_locked_target_weeks=[date(2026, 2, 23)],
        dry_run_target_weeks=[date(2026, 3, 9)],
    )

    with patch(
        "nomina.core.management.commands.sync_fliits.run_fliits_sync",
        return_value=summary,
    ) as run_sync:
        call_command("sync_fliits", "--days", "3", "--dry-run")

    run_sync.assert_called_once_with(days=3, dry_run=True)
    assert (
        "Sync complete: 0 updated, 0 skipped, 1 dry-run; "
        "targets: 1 updated, 1 skipped, 1 dry-run"
    ) in capsys.readouterr().out


def test_sync_command_converts_sync_failure_to_command_error():
    with (
        patch(
            "nomina.core.management.commands.sync_fliits.run_fliits_sync",
            side_effect=RuntimeError("source unavailable"),
        ),
        pytest.raises(CommandError, match="source unavailable"),
    ):
        call_command("sync_fliits")
