from __future__ import annotations

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


DOMAIN_USER_TABLES = [
    "daily_records",
    "weekly_bonuses",
    "monthly_ranking",
    "weekly_targets",
    "anticipos",
    "nomina_records",
    "report_dispatch_logs",
]


def _get_or_create_primary_admin(AuthUser):
    admin = AuthUser.objects.filter(is_superuser=True).order_by("id").first()
    if admin is not None:
        return admin

    username = "admin"
    suffix = 1
    while AuthUser.objects.filter(username=username).exists():
        suffix += 1
        username = f"admin_{suffix}"

    return AuthUser.objects.create(
        username=username,
        password="!",
        is_staff=True,
        is_superuser=True,
        is_active=True,
        date_joined=django.utils.timezone.now(),
    )


def _legacy_username(legacy_user) -> str:
    return legacy_user.username or f"telegram_{legacy_user.telegram_id}"


def _available_legacy_username(AuthUser, legacy_user) -> str:
    base_username = _legacy_username(legacy_user)
    username = base_username
    suffix = 1
    while AuthUser.objects.filter(username=username).exists():
        username = f"{base_username}_{suffix}"
        suffix += 1
    return username


def _copy_legacy_users_to_auth(apps, schema_editor):
    AuthUser = apps.get_model("auth", "User")
    LegacyUser = apps.get_model("core", "User")
    TelegramProfile = apps.get_model("core", "TelegramProfile")
    _get_or_create_primary_admin(AuthUser)
    user_id_map: dict[int, int] = {}

    for legacy_user in LegacyUser.objects.order_by("id"):
        username = _available_legacy_username(AuthUser, legacy_user)
        auth_user = AuthUser.objects.create(
            username=username,
            password="!",
            is_staff=False,
            is_superuser=False,
            is_active=True,
            date_joined=legacy_user.created_at or django.utils.timezone.now(),
        )

        user_id_map[legacy_user.id] = auth_user.id
        TelegramProfile.objects.get_or_create(
            user=auth_user,
            defaults={
                "telegram_chat_id": legacy_user.telegram_id,
                "telegram_username": legacy_user.username,
                "created_at": legacy_user.created_at or django.utils.timezone.now(),
            },
        )

    with schema_editor.connection.cursor() as cursor:
        for legacy_user_id, auth_user_id in user_id_map.items():
            if legacy_user_id == auth_user_id:
                continue
            for table_name in DOMAIN_USER_TABLES:
                # Drop constraint temporarily so we can update to an ID that doesn't exist in the old table
                try:
                    cursor.execute(
                        f'ALTER TABLE "{table_name}" DROP CONSTRAINT IF EXISTS "{table_name}_user_id_fkey"'
                    )
                except Exception:
                    pass
                cursor.execute(
                    f'UPDATE "{table_name}" SET user_id = %s WHERE user_id = %s',
                    [auth_user_id, legacy_user_id],
                )


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("core", "0010_telegram_persistence"),
    ]

    operations = [
        migrations.CreateModel(
            name="TelegramProfile",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                (
                    "telegram_chat_id",
                    models.BigIntegerField(blank=True, null=True, unique=True),
                ),
                (
                    "telegram_username",
                    models.CharField(blank=True, max_length=64, null=True),
                ),
                ("link_uuid", models.UUIDField(blank=True, null=True, unique=True)),
                (
                    "created_at",
                    models.DateTimeField(default=django.utils.timezone.now),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="telegram_profile",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={"db_table": "telegram_profiles"},
        ),
        migrations.RunPython(_copy_legacy_users_to_auth, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="dailyrecord",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="daily_records",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="weeklybonus",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="weekly_bonuses",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="monthlyranking",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="monthly_ranking",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="weeklytarget",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="weekly_targets",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="anticipo",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="anticipos",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="nominarecord",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="nomina_records",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="reportdispatchlog",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="report_dispatch_logs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.DeleteModel(name="User"),
    ]
