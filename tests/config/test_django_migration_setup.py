from pathlib import Path

from nomina.config.env import django_database_url_from_env, parse_csv_env


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_django_project_files_exist_in_nomina_package():
    expected_files = [
        PROJECT_ROOT / "nomina" / "manage.py",
        PROJECT_ROOT / "nomina" / "config" / "__init__.py",
        PROJECT_ROOT / "nomina" / "config" / "settings.py",
        PROJECT_ROOT / "nomina" / "config" / "urls.py",
    ]

    missing = [
        str(path.relative_to(PROJECT_ROOT))
        for path in expected_files
        if not path.exists()
    ]

    assert missing == []


def test_parse_csv_env_trims_entries_and_uses_defaults():
    assert parse_csv_env("localhost, 127.0.0.1 ,example.com") == [
        "localhost",
        "127.0.0.1",
        "example.com",
    ]
    assert parse_csv_env("", default=["localhost"]) == ["localhost"]


def test_django_database_url_normalizes_sqlalchemy_async_drivers():
    assert (
        django_database_url_from_env(
            "postgresql+asyncpg://user:pass@db:5432/nomina_bot"
        )
        == "postgresql://user:pass@db:5432/nomina_bot"
    )
    assert (
        django_database_url_from_env(
            "postgresql+psycopg://user:pass@db:5432/nomina_bot"
        )
        == "postgresql://user:pass@db:5432/nomina_bot"
    )
    assert (
        django_database_url_from_env("postgresql://user:pass@db:5432/nomina_bot")
        == "postgresql://user:pass@db:5432/nomina_bot"
    )


def test_requirements_include_django_stack_dependencies():
    requirements = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")

    for dependency in [
        "Django",
        "django-environ",
        "celery",
        "redis",
        "psycopg",
    ]:
        assert dependency in requirements


def test_env_example_documents_django_runtime_settings():
    env_example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")

    assert "DJANGO_SECRET_KEY=" in env_example
    assert "DJANGO_DEBUG=" in env_example
    assert "DJANGO_ALLOWED_HOSTS=" in env_example
