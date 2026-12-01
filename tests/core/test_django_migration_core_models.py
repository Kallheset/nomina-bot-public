import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import django
from django.apps import apps
from django.conf import settings
from django.db import models


PROJECT_ROOT = Path(__file__).resolve().parents[2]


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")
django.setup()


CORE_TABLES = [
    "users",
    "telegram_profiles",
    "daily_records",
    "weekly_bonuses",
    "monthly_ranking",
    "weekly_targets",
    "anticipos",
    "nomina_records",
    "nomina_record_lines",
    "report_dispatch_logs",
]


def field(model_name: str, field_name: str):
    model = apps.get_model("core", model_name)
    return model._meta.get_field(field_name)


def assert_decimal_field(
    model_name: str, field_name: str, max_digits: int, decimal_places: int
):
    decimal_field = field(model_name, field_name)

    assert isinstance(decimal_field, models.DecimalField)
    assert decimal_field.max_digits == max_digits
    assert decimal_field.decimal_places == decimal_places


def test_core_app_is_installed_with_explicit_existing_table_names():
    assert "nomina.core" in settings.INSTALLED_APPS

    table_names = {
        model.__name__: model._meta.db_table
        for model in apps.get_app_config("core").get_models()
    }

    assert table_names == {
        "TelegramProfile": "telegram_profiles",
        "DailyRecord": "daily_records",
        "WeeklyBonus": "weekly_bonuses",
        "MonthlyRanking": "monthly_ranking",
        "WeeklyTarget": "weekly_targets",
        "Anticipo": "anticipos",
        "NominaRecord": "nomina_records",
        "NominaRecordLine": "nomina_record_lines",
        "ReportDispatchLog": "report_dispatch_logs",
        "FailedWebhookLog": "failed_webhook_logs",
        "TelegramConversationState": "telegram_conversation_states",
        "TelegramPersistenceData": "telegram_persistence_data",
    }


def test_core_models_preserve_sqlalchemy_column_types_constraints_and_relationships():
    assert (
        field("TelegramProfile", "user").remote_field.model._meta.db_table
        == "auth_user"
    )
    assert field("TelegramProfile", "user").remote_field.on_delete is models.CASCADE
    assert isinstance(
        field("TelegramProfile", "telegram_chat_id"), models.BigIntegerField
    )
    assert field("TelegramProfile", "telegram_chat_id").unique is True
    assert field("TelegramProfile", "telegram_chat_id").null is True
    assert field("TelegramProfile", "telegram_username").max_length == 64
    assert field("TelegramProfile", "telegram_username").null is True
    assert isinstance(field("TelegramProfile", "link_uuid"), models.UUIDField)
    assert field("TelegramProfile", "link_uuid").unique is True

    assert apps.get_model("core", "DailyRecord")._meta.unique_together == (
        ("user", "fecha"),
    )
    assert field("DailyRecord", "user").remote_field.model._meta.db_table == "auth_user"
    assert field("DailyRecord", "user").null is False
    assert isinstance(field("DailyRecord", "fecha"), models.DateField)
    assert isinstance(field("DailyRecord", "total_pedidos"), models.IntegerField)
    assert_decimal_field("DailyRecord", "agrupados", 6, 1)
    assert_decimal_field("DailyRecord", "simples", 6, 1)
    assert isinstance(field("DailyRecord", "dist_t1"), models.IntegerField)
    assert isinstance(field("DailyRecord", "dist_t2"), models.IntegerField)
    assert isinstance(field("DailyRecord", "dist_t3"), models.IntegerField)
    assert isinstance(field("DailyRecord", "dist_bonus"), models.GeneratedField)
    assert field("DailyRecord", "dist_bonus").db_persist is True
    assert field("DailyRecord", "dist_bonus").null is True
    assert_decimal_field("DailyRecord", "propinas", 8, 2)
    assert_decimal_field("DailyRecord", "horas", 4, 1)
    assert isinstance(field("DailyRecord", "notas"), models.TextField)
    assert field("DailyRecord", "created_at").null is True
    assert field("DailyRecord", "updated_at").null is True

    assert apps.get_model("core", "WeeklyBonus")._meta.unique_together == (
        ("user", "semana_inicio"),
    )
    assert isinstance(field("WeeklyBonus", "logrado"), models.BooleanField)
    assert field("WeeklyBonus", "logrado").null is True
    assert_decimal_field("WeeklyBonus", "bonus_importe", 8, 2)

    assert apps.get_model("core", "MonthlyRanking")._meta.unique_together == (
        ("user", "anio_mes"),
    )
    assert_decimal_field("MonthlyRanking", "premio", 8, 2)

    assert apps.get_model("core", "WeeklyTarget")._meta.unique_together == (
        ("user", "semana_inicio"),
    )
    for name in ["tier1_pedidos", "tier2_pedidos", "tier3_pedidos"]:
        assert field("WeeklyTarget", name).null is False
        assert isinstance(field("WeeklyTarget", name), models.IntegerField)
    for name in ["tier1_premio", "tier2_premio", "tier3_premio"]:
        assert field("WeeklyTarget", name).null is False
        assert_decimal_field("WeeklyTarget", name, 8, 2)

    assert_decimal_field("Anticipo", "importe", 10, 2)
    assert isinstance(field("Anticipo", "notas"), models.TextField)
    assert apps.get_model("core", "Anticipo")._meta.unique_together == (
        ("user", "fecha_cobro"),
    )

    assert field("NominaRecord", "tipo").max_length == 32
    assert apps.get_model("core", "NominaRecord")._meta.unique_together == (
        ("user", "periodo_inicio", "periodo_fin", "tipo"),
    )
    assert field("NominaRecord", "estado").max_length == 32
    assert field("NominaRecord", "source").max_length == 32
    for name in ["receipt_payload", "expected_payload", "diff_payload"]:
        assert isinstance(field("NominaRecord", name), models.JSONField)
    for name in ["bruto", "retenciones", "anticipos_pagados", "neto"]:
        assert_decimal_field("NominaRecord", name, 10, 2)

    assert (
        field("NominaRecordLine", "nomina_record").remote_field.model._meta.db_table
        == "nomina_records"
    )
    assert field("NominaRecordLine", "concept_code").max_length == 64
    assert field("NominaRecordLine", "label").max_length == 160
    assert isinstance(field("NominaRecordLine", "metadata_json"), models.JSONField)
    assert field("NominaRecordLine", "sort_order").null is False

    assert (
        field("ReportDispatchLog", "user").remote_field.model._meta.db_table
        == "auth_user"
    )
    assert isinstance(field("ReportDispatchLog", "period_start"), models.DateField)
    assert field("ReportDispatchLog", "report_type").max_length == 32
    assert isinstance(field("ReportDispatchLog", "sent_at"), models.DateTimeField)
    assert field("ReportDispatchLog", "sent_at").null is True
    assert field("ReportDispatchLog", "sent_at").blank is True

    assert isinstance(field("FailedWebhookLog", "payload"), models.JSONField)
    assert isinstance(field("FailedWebhookLog", "error"), models.TextField)
    assert isinstance(field("FailedWebhookLog", "is_resolved"), models.BooleanField)
    assert field("FailedWebhookLog", "is_resolved").default is False
    assert isinstance(field("FailedWebhookLog", "created_at"), models.DateTimeField)


def test_models_with_sqlalchemy_onupdate_refresh_updated_at_on_each_save():
    for model_name in ["DailyRecord", "WeeklyBonus", "WeeklyTarget"]:
        updated_at = field(model_name, "updated_at")

        assert isinstance(updated_at, models.DateTimeField)
        assert updated_at.auto_now is True
        assert updated_at.null is True
        assert updated_at.blank is True


def test_core_models_define_database_check_constraints_for_payroll_invariants():
    expected_constraints = {
        "DailyRecord": {
            "daily_records_non_negative_values",
            "daily_records_grouped_orders_fit_total",
        },
        "WeeklyBonus": {
            "weekly_bonuses_non_negative_values",
        },
        "WeeklyTarget": {
            "weekly_targets_non_negative_values",
        },
        "MonthlyRanking": {
            "monthly_ranking_valid_position",
            "monthly_ranking_non_negative_prize",
        },
        "Anticipo": {
            "anticipos_valid_period",
            "anticipos_non_negative_amount",
        },
        "NominaRecord": {
            "nomina_records_valid_period",
        },
        "NominaRecordLine": {
            "nomina_record_lines_non_negative_sort_order",
        },
        "ReportDispatchLog": {
            "report_dispatch_logs_unique_dispatch",
        },
        "FailedWebhookLog": set(),
    }

    for model_name, expected_names in expected_constraints.items():
        model = apps.get_model("core", model_name)
        constraint_names = {constraint.name for constraint in model._meta.constraints}

        assert expected_names <= constraint_names


def test_failed_webhook_log_defines_triage_index():
    model = apps.get_model("core", "FailedWebhookLog")
    index = model._meta.indexes[0]

    assert index.name == "failed_webhooks_triage_idx"
    assert index.fields == ["is_resolved", "created_at"]


def test_initial_core_migration_fake_initial_marks_existing_tables_without_touching_them(
    tmp_path,
):
    database_path = tmp_path / "fake_initial.sqlite3"
    with sqlite3.connect(database_path) as db:
        for table_name in CORE_TABLES:
            columns = "id integer primary key"
            if table_name == "nomina_records":
                columns += ", user_id integer not null"
            db.execute(f'CREATE TABLE "{table_name}" ({columns})')
        db.execute('INSERT INTO "users" (id) VALUES (1)')
        untouched_table_shapes_before = {
            table_name: db.execute(f'PRAGMA table_info("{table_name}")').fetchall()
            for table_name in CORE_TABLES
        }

    env = os.environ.copy()
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "nomina.config.settings",
            "DATABASE_URL": f"sqlite:///{database_path.as_posix()}",
        }
    )
    result = subprocess.run(
        [
            sys.executable,
            "nomina/manage.py",
            "migrate",
            "core",
            "0001",
            "--fake-initial",
            "--verbosity",
            "1",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Applying core.0001_initial... FAKED" in result.stdout

    with sqlite3.connect(database_path) as db:
        applied = db.execute(
            "select count(*) from django_migrations where app = ? and name = ?",
            ("core", "0001_initial"),
        ).fetchone()[0]
        assert applied == 1

        untouched_table_shapes = {
            table_name: db.execute(f'PRAGMA table_info("{table_name}")').fetchall()
            for table_name in CORE_TABLES
        }

    assert untouched_table_shapes == untouched_table_shapes_before

    with sqlite3.connect(database_path) as db:
        legacy_count = db.execute('SELECT count(*) FROM "users"').fetchone()[0]

    assert legacy_count == 1
