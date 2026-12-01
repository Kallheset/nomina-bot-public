from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0009_failedwebhooklog"),
    ]

    operations = [
        migrations.CreateModel(
            name="TelegramConversationState",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("handler_name", models.CharField(max_length=128)),
                ("conversation_key", models.JSONField()),
                ("conversation_key_text", models.CharField(max_length=255)),
                ("state", models.JSONField()),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "telegram_conversation_states",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("handler_name", "conversation_key_text"),
                        name="telegram_conversation_unique_key",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="TelegramPersistenceData",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                (
                    "scope",
                    models.CharField(choices=[("user", "User")], max_length=16),
                ),
                ("scope_key", models.CharField(max_length=255)),
                ("data", models.JSONField(default=dict)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "telegram_persistence_data",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("scope", "scope_key"),
                        name="telegram_persistence_unique_scope_key",
                    )
                ],
            },
        ),
    ]
