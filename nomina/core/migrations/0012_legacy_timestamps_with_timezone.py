from __future__ import annotations

from django.db import migrations


LEGACY_TIMESTAMP_COLUMNS = (
    ("anticipos", "created_at"),
    ("daily_records", "created_at"),
    ("daily_records", "updated_at"),
    ("monthly_ranking", "created_at"),
    ("nomina_record_lines", "created_at"),
    ("nomina_records", "created_at"),
    ("weekly_bonuses", "created_at"),
    ("weekly_bonuses", "updated_at"),
    ("weekly_targets", "created_at"),
    ("weekly_targets", "updated_at"),
)


def _convert_timestamp_columns(schema_editor, *, target_type: str) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return

    with schema_editor.connection.cursor() as cursor:
        for table_name, column_name in LEGACY_TIMESTAMP_COLUMNS:
            quoted_table = schema_editor.quote_name(table_name)
            quoted_column = schema_editor.quote_name(column_name)
            cursor.execute(
                f"ALTER TABLE {quoted_table} "
                f"ALTER COLUMN {quoted_column} TYPE {target_type} "
                f"USING {quoted_column} AT TIME ZONE 'UTC'"
            )


def forwards_legacy_timestamps_with_timezone(apps, schema_editor) -> None:
    _convert_timestamp_columns(
        schema_editor,
        target_type="timestamp with time zone",
    )


def backwards_legacy_timestamps_without_timezone(apps, schema_editor) -> None:
    _convert_timestamp_columns(
        schema_editor,
        target_type="timestamp without time zone",
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0011_multi_user_identity"),
    ]

    operations = [
        migrations.RunPython(
            forwards_legacy_timestamps_with_timezone,
            backwards_legacy_timestamps_without_timezone,
        ),
    ]
