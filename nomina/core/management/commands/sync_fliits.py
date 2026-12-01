from django.core.management.base import BaseCommand, CommandError

from nomina.core.tasks import run_fliits_sync


class Command(BaseCommand):
    help = "Apply FLiiTS weekly email reports (IMAP) to daily records and targets."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=14)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            summary = run_fliits_sync(days=options["days"], dry_run=options["dry_run"])
        except Exception as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            "Sync complete: "
            f"{len(summary.updated_dates)} updated, "
            f"{len(summary.skipped_locked_dates)} skipped, "
            f"{len(summary.dry_run_dates)} dry-run; "
            f"targets: {len(summary.updated_target_weeks)} updated, "
            f"{len(summary.skipped_locked_target_weeks)} skipped, "
            f"{len(summary.dry_run_target_weeks)} dry-run"
        )
