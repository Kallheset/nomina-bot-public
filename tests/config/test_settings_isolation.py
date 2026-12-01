import os
import subprocess
import sys
from pathlib import Path
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def run_django_setup(extra_env):
    """
    Runs django.setup() in a subprocess with a customized environment.
    Returns the CompletedProcess instance.
    """
    env = os.environ.copy()
    for var in [
        "DATABASE_URL",
        "TEST_DATABASE_URL",
        "DJANGO_DEBUG",
        "USE_POSTGRES_TESTS",
    ]:
        env.pop(var, None)
    for k, v in extra_env.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v

    env["DJANGO_SETTINGS_MODULE"] = "nomina.config.settings"

    cmd = [
        sys.executable,
        "-c",
        "import django; from django.conf import settings; django.setup(); print('SETUP_SUCCESS')",
    ]

    return subprocess.run(
        cmd, capture_output=True, text=True, env=env, cwd=str(PROJECT_ROOT)
    )


def test_production_fails_when_database_url_missing():
    # When DJANGO_DEBUG=False and DATABASE_URL is not set or empty, django setup should fail
    res = run_django_setup(
        {
            "DJANGO_DEBUG": "False",
            "DATABASE_URL": "",
        }
    )
    assert res.returncode != 0
    assert "ImproperlyConfigured" in res.stderr


def test_production_fails_when_database_url_uses_dev_default():
    # Default dev URL should fail when DJANGO_DEBUG=False
    res = run_django_setup(
        {
            "DJANGO_DEBUG": "False",
            "DATABASE_URL": "postgresql://postgres:postgres@db:5432/nomina_bot",
        }
    )
    assert res.returncode != 0
    assert "ImproperlyConfigured" in res.stderr


def test_production_fails_when_database_url_has_weak_password():
    # Weak password '123456'
    res = run_django_setup(
        {
            "DJANGO_DEBUG": "False",
            "DATABASE_URL": "postgresql://myuser:123456@prod-db:5432/nomina_prod",
            # A valid key, so the weak-password check is the one that fails.
            "DJANGO_SECRET_KEY": "some-production-level-secret-key-123456",
            "SECRET_TOKEN": "some-token",
        }
    )
    assert res.returncode != 0
    assert "ImproperlyConfigured" in res.stderr
    assert "weak password" in res.stderr.lower()


def test_production_fails_when_database_url_password_matches_username():
    # Password matches username
    res = run_django_setup(
        {
            "DJANGO_DEBUG": "False",
            "DATABASE_URL": "postgresql://admin_user:admin_user@prod-db:5432/nomina_prod",
            # A valid key, so the weak-password check is the one that fails.
            "DJANGO_SECRET_KEY": "some-production-level-secret-key-123456",
            "SECRET_TOKEN": "some-token",
        }
    )
    assert res.returncode != 0
    assert "ImproperlyConfigured" in res.stderr
    assert "weak password" in res.stderr.lower()


def test_production_succeeds_with_strong_database_url():
    # Valid DATABASE_URL with a strong password and DJANGO_DEBUG=False
    res = run_django_setup(
        {
            "DJANGO_DEBUG": "False",
            "DATABASE_URL": "postgresql://app_prod_user:kS9_mQ2_pL8_xZ!5vR@prod-db:5432/nomina_prod",
            "DJANGO_SECRET_KEY": "some-production-level-secret-key-123456",
            "SECRET_TOKEN": "some-token",
        }
    )
    assert res.returncode == 0
    assert "SETUP_SUCCESS" in res.stdout


def run_test_settings_setup(extra_env):
    """
    Runs django.setup() in a subprocess using test settings with a customized environment.
    """
    env = os.environ.copy()
    for var in [
        "DATABASE_URL",
        "TEST_DATABASE_URL",
        "DJANGO_DEBUG",
        "USE_POSTGRES_TESTS",
    ]:
        env.pop(var, None)
    for k, v in extra_env.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    env["DJANGO_SETTINGS_MODULE"] = "nomina.config.test_settings"
    if "DJANGO_DEBUG" not in env:
        env["DJANGO_DEBUG"] = "True"
    cmd = [
        sys.executable,
        "-c",
        "import django; from django.conf import settings; django.setup(); print('SETUP_SUCCESS')",
    ]
    return subprocess.run(
        cmd, capture_output=True, text=True, env=env, cwd=str(PROJECT_ROOT)
    )


def test_test_settings_fails_when_test_db_url_does_not_start_with_test():
    res = run_test_settings_setup(
        {
            "TEST_DATABASE_URL": "postgresql://postgres:postgres@db:5432/my_dev_db",
        }
    )
    assert res.returncode != 0
    assert "ImproperlyConfigured" in res.stderr
    assert "must start with 'test_'" in res.stderr


def test_test_settings_succeeds_when_test_db_url_starts_with_test():
    res = run_test_settings_setup(
        {
            "TEST_DATABASE_URL": "postgresql://postgres:postgres@db:5432/test_my_dev_db",
        }
    )
    assert res.returncode == 0
    assert "SETUP_SUCCESS" in res.stdout


def test_test_settings_fails_when_use_postgres_tests_is_true_but_database_url_lacks_test_prefix():
    res = run_test_settings_setup(
        {
            "USE_POSTGRES_TESTS": "True",
            "DATABASE_URL": "postgresql://postgres:postgres@db:5432/my_dev_db",
            "TEST_DATABASE_URL": "",
        }
    )
    assert res.returncode != 0
    assert "ImproperlyConfigured" in res.stderr
    assert "must start with 'test_'" in res.stderr


def test_test_settings_succeeds_when_use_postgres_tests_is_true_and_database_url_has_test_prefix():
    res = run_test_settings_setup(
        {
            "USE_POSTGRES_TESTS": "True",
            "DATABASE_URL": "postgresql://postgres:postgres@db:5432/test_my_dev_db",
            "TEST_DATABASE_URL": "",
        }
    )
    assert res.returncode == 0
    assert "SETUP_SUCCESS" in res.stdout


def test_settings_exposes_telegram_runtime_configuration():
    env = os.environ.copy()
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "nomina.config.settings",
            "DJANGO_DEBUG": "True",
            "TELEGRAM_BOT_TOKEN": "123:test-token",
            "WEBHOOK_URL": "https://example.test/webhook/telegram/",
        }
    )
    cmd = [
        sys.executable,
        "-c",
        (
            "import django; django.setup(); "
            "from django.conf import settings; "
            "print(settings.TELEGRAM_BOT_TOKEN); "
            "print(settings.WEBHOOK_URL)"
        ),
    ]

    res = subprocess.run(
        cmd, capture_output=True, text=True, env=env, cwd=str(PROJECT_ROOT)
    )

    assert res.returncode == 0
    assert "123:test-token" in res.stdout
    assert "https://example.test/webhook/telegram/" in res.stdout


def test_settings_exposes_sync_credentials_and_converts_imap_port():
    env = os.environ.copy()
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "nomina.config.settings",
            "DJANGO_DEBUG": "True",
            "IMAP_HOST": "imap.example.test",
            "IMAP_PORT": "1993",
            "IMAP_USERNAME": "mail@example.test",
            "IMAP_PASSWORD": "imap-secret",
            "IMAP_FLIITS_SENDER_DOMAIN": "reports.fliits.example.test",
            "IMAP_TRUSTED_AUTHSERV_ID": "mx.mail.example.test",
        }
    )
    cmd = [
        sys.executable,
        "-c",
        (
            "import django; django.setup(); "
            "from django.conf import settings; "
            "print(settings.IMAP_HOST); "
            "print(settings.IMAP_PORT); "
            "print(settings.IMAP_USERNAME); "
            "print(settings.IMAP_FLIITS_SENDER_DOMAIN); "
            "print(settings.IMAP_TRUSTED_AUTHSERV_ID)"
        ),
    ]

    res = subprocess.run(
        cmd, capture_output=True, text=True, env=env, cwd=str(PROJECT_ROOT)
    )

    assert res.returncode == 0
    assert "imap.example.test" in res.stdout
    assert "1993" in res.stdout
    assert "mail@example.test" in res.stdout
    assert "reports.fliits.example.test" in res.stdout
    assert "mx.mail.example.test" in res.stdout


def test_settings_uses_the_secure_default_imap_port_when_unset():
    env = os.environ.copy()
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "nomina.config.settings",
            "DJANGO_DEBUG": "True",
        }
    )
    env.pop("IMAP_PORT", None)
    cmd = [
        sys.executable,
        "-c",
        (
            "import django; django.setup(); "
            "from django.conf import settings; print(settings.IMAP_PORT)"
        ),
    ]

    res = subprocess.run(
        cmd, capture_output=True, text=True, env=env, cwd=str(PROJECT_ROOT)
    )

    assert res.returncode == 0
    assert res.stdout.strip().endswith("993")


def test_backup_script_execution_and_rotation(tmp_path):
    # We will test the backup script by running it (or attempting to run it)
    backup_script = PROJECT_ROOT / "scripts" / "backup.sh"
    backups_dir = PROJECT_ROOT / "backups"

    # Skip if .env doesn't exist (e.g. in CI environment)
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        pytest.skip(
            "Skipping backup script test because .env file is missing (CI environment)"
        )

    # Skip when the current test runtime cannot invoke Docker Compose. This happens
    # inside the app container, where Docker is available to the host but not inside
    # the container filesystem.
    import shutil

    if shutil.which("docker") is None:
        pytest.skip("Skipping backup script test because docker CLI is unavailable")

    # Skip if docker compose is not running or db container is not available
    res_check = subprocess.run(
        ["docker", "compose", "ps", "db", "--status", "running", "-q"],
        capture_output=True,
        text=True,
        cwd=str(PROJECT_ROOT),
    )
    if res_check.returncode != 0 or not res_check.stdout.strip():
        pytest.skip(
            "Skipping backup script test because 'db' service is not running in Docker Compose"
        )

    # Clean up backups directory only after external prerequisites are satisfied.
    if backups_dir.exists():
        # Keep track of files to restore or just clear
        shutil.rmtree(backups_dir)
    backups_dir.mkdir(parents=True, exist_ok=True)

    # Create an old mock backup file (older than 7 days) to test pruning
    # Python time: 8 days ago
    import time

    old_file = backups_dir / "backup_20200101_000000.sql"
    old_file.write_text("Mock PostgreSQL dump content")
    eight_days_ago = time.time() - (8 * 24 * 3600)
    os.utime(old_file, (eight_days_ago, eight_days_ago))

    bash_exec = "bash"
    git_bash = r"C:\Program Files\Git\bin\bash.exe"
    if os.name == "nt" and os.path.exists(git_bash):
        bash_exec = git_bash

    script_path = backup_script.as_posix()
    if len(script_path) > 1 and script_path[1] == ":":
        if "Git" in bash_exec:
            script_path = "/" + script_path[0].lower() + script_path[2:]
        else:
            script_path = "/mnt/" + script_path[0].lower() + script_path[2:]

    res = subprocess.run([bash_exec, script_path], capture_output=True, text=True)

    assert res.returncode == 0

    # Check that a new backup file is created
    sql_files = list(backups_dir.glob("backup_*.sql"))
    # We should have exactly one file if the old one was deleted and a new one was created,
    # or two if we created a new one and the old one was not deleted.
    # Actually, we should check that the old one was deleted (pruned).
    assert not old_file.exists(), "Old backup file was not pruned"

    # The new backup file should exist and contain pg_dump output
    new_files = [f for f in sql_files if f != old_file]
    assert len(new_files) == 1, "New backup file was not created"

    new_backup = new_files[0]
    content = new_backup.read_text(encoding="utf-8", errors="ignore")
    assert (
        "PostgreSQL database dump" in content
        or "pg_dump" in content
        or len(content) > 0
    )


def test_test_settings_load_without_debug_or_a_django_secret_key():
    # CI runs with no .env, DJANGO_DEBUG unset (False) and no DJANGO_SECRET_KEY;
    # production settings now require that key, so test settings must supply it.
    env = os.environ.copy()
    for var in ["DJANGO_SECRET_KEY", "TEST_DATABASE_URL"]:
        env.pop(var, None)
    env.update(
        {
            # Set explicitly: a developer .env would otherwise hide a missing one.
            "DATABASE_URL": "sqlite:///:memory:",
            "DJANGO_DEBUG": "False",
            "SECRET_TOKEN": "test-secret",
            "USE_POSTGRES_TESTS": "False",
            "DJANGO_SETTINGS_MODULE": "nomina.config.test_settings",
        }
    )
    res = subprocess.run(
        [sys.executable, "-c", "import django; django.setup(); print('SETUP_OK')"],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(PROJECT_ROOT),
    )

    assert res.returncode == 0, res.stderr[-500:]
    assert "SETUP_OK" in res.stdout
