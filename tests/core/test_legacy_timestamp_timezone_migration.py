from __future__ import annotations

import importlib

from django.db import migrations


migration = importlib.import_module(
    "nomina.core.migrations.0012_legacy_timestamps_with_timezone"
)


EXPECTED_LEGACY_TIMESTAMP_COLUMNS = (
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


class RecordingCursor:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        return None

    def execute(self, statement: str) -> None:
        self.statements.append(statement)


class RecordingConnection:
    vendor = "postgresql"

    def __init__(self) -> None:
        self.recording_cursor = RecordingCursor()

    def cursor(self) -> RecordingCursor:
        return self.recording_cursor


class RecordingSchemaEditor:
    def __init__(self, connection=None) -> None:
        self.connection = connection or RecordingConnection()

    def quote_name(self, name: str) -> str:
        return f'"{name}"'


def test_migration_covers_every_legacy_initial_timestamp_column():
    assert migration.LEGACY_TIMESTAMP_COLUMNS == EXPECTED_LEGACY_TIMESTAMP_COLUMNS


def test_forward_conversion_interprets_legacy_naive_values_as_utc():
    schema_editor = RecordingSchemaEditor()

    migration.forwards_legacy_timestamps_with_timezone(None, schema_editor)

    statements = schema_editor.connection.recording_cursor.statements
    assert len(statements) == len(EXPECTED_LEGACY_TIMESTAMP_COLUMNS)
    for (table_name, column_name), statement in zip(
        EXPECTED_LEGACY_TIMESTAMP_COLUMNS, statements, strict=True
    ):
        assert f'ALTER TABLE "{table_name}"' in statement
        assert (
            f'ALTER COLUMN "{column_name}" TYPE timestamp with time zone' in statement
        )
        assert f"USING \"{column_name}\" AT TIME ZONE 'UTC'" in statement


def test_reverse_conversion_produces_utc_naive_values():
    schema_editor = RecordingSchemaEditor()

    migration.backwards_legacy_timestamps_without_timezone(None, schema_editor)

    statements = schema_editor.connection.recording_cursor.statements
    assert len(statements) == len(EXPECTED_LEGACY_TIMESTAMP_COLUMNS)
    for (_, column_name), statement in zip(
        EXPECTED_LEGACY_TIMESTAMP_COLUMNS, statements, strict=True
    ):
        assert (
            f'ALTER COLUMN "{column_name}" TYPE timestamp without time zone'
            in statement
        )
        assert f"USING \"{column_name}\" AT TIME ZONE 'UTC'" in statement


def test_conversion_is_a_safe_noop_outside_postgresql():
    class SQLiteConnection:
        vendor = "sqlite"

        def cursor(self):
            raise AssertionError("SQLite no-op must not open a cursor")

    schema_editor = RecordingSchemaEditor(connection=SQLiteConnection())

    migration.forwards_legacy_timestamps_with_timezone(None, schema_editor)
    migration.backwards_legacy_timestamps_without_timezone(None, schema_editor)


def test_migration_is_reversible_without_model_state_operations():
    assert migration.Migration.dependencies == [("core", "0011_multi_user_identity")]
    assert len(migration.Migration.operations) == 1
    operation = migration.Migration.operations[0]
    assert isinstance(operation, migrations.RunPython)
    assert operation.code is migration.forwards_legacy_timestamps_with_timezone
    assert (
        operation.reverse_code is migration.backwards_legacy_timestamps_without_timezone
    )
