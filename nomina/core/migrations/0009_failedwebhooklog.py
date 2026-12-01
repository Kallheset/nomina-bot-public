from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0008_reportdispatchlog_in_progress_status"),
    ]

    operations = [
        migrations.CreateModel(
            name="FailedWebhookLog",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("payload", models.JSONField()),
                ("error", models.TextField()),
                ("is_resolved", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "failed_webhook_logs",
                "indexes": [
                    models.Index(
                        fields=["is_resolved", "created_at"],
                        name="failed_webhooks_triage_idx",
                    ),
                ],
            },
        ),
    ]
