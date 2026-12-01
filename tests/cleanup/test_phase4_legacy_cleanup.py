from __future__ import annotations

import ast
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
LEGACY_DEPENDENCIES = {
    "fastapi",
    "uvicorn",
    "sqlalchemy",
    "alembic",
    "streamlit",
    "asyncpg",
}


def _requirements_names() -> set[str]:
    names: set[str] = set()
    for line in (
        (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    ):
        normalized = line.strip().lower()
        if not normalized or normalized.startswith("#"):
            continue
        name = (
            normalized.split("[", 1)[0]
            .split("=", 1)[0]
            .split("<", 1)[0]
            .split(">", 1)[0]
        )
        names.add(name)
    return names


def _imports_from(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".", 1)[0])
    return imports


def test_legacy_runtime_directories_are_removed_without_deleting_django_project():
    assert (PROJECT_ROOT / "nomina").is_dir()
    assert [
        path.name
        for path in (
            PROJECT_ROOT / "app",
            PROJECT_ROOT / "alembic",
            PROJECT_ROOT / "dashboard",
        )
        if path.exists()
    ] == []


def test_legacy_exploration_scripts_are_removed():
    legacy_scripts = [
        PROJECT_ROOT / "inspect_db.py",
        PROJECT_ROOT / "inspect_db2.py",
        PROJECT_ROOT / "query_db.py",
        PROJECT_ROOT / "scripts" / "verify_pg_fake_initial.py",
    ]

    assert [
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in legacy_scripts
        if path.exists()
    ] == []


def test_legacy_row_factory_test_utility_is_removed():
    assert not (PROJECT_ROOT / "tests" / "row_factory.py").exists()


def test_accounts_registration_logic_is_removed():
    accounts_files = {
        path.relative_to(PROJECT_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in (PROJECT_ROOT / "nomina" / "accounts").glob("*.py")
    }

    forbidden_fragments = [
        "ProductRegistrationForm",
        "UserCreationForm",
        "register_view",
        "auth/register.html",
    ]
    offenders = {
        filename: [fragment for fragment in forbidden_fragments if fragment in content]
        for filename, content in accounts_files.items()
    }

    assert {
        filename: fragments for filename, fragments in offenders.items() if fragments
    } == {}


def test_bot_messages_unused_constants_are_removed():
    messages_source = (PROJECT_ROOT / "nomina" / "bot" / "messages.py").read_text(
        encoding="utf-8"
    )

    assert "DIAS_ES" not in messages_source
    assert "MESES_ES" not in messages_source


def test_runtime_dependencies_only_include_django_stack():
    requirements = _requirements_names()

    assert LEGACY_DEPENDENCIES.isdisjoint(requirements)
    assert {"django", "django-environ", "celery", "redis", "psycopg"}.issubset(
        requirements
    )


def test_django_runtime_has_no_imports_from_legacy_packages():
    forbidden_roots = {
        "app",
        "dashboard",
        "fastapi",
        "sqlalchemy",
        "streamlit",
        "alembic",
    }
    offenders = {
        path.relative_to(PROJECT_ROOT).as_posix(): sorted(
            _imports_from(path) & forbidden_roots
        )
        for path in (PROJECT_ROOT / "nomina").rglob("*.py")
        if (_imports_from(path) & forbidden_roots)
    }

    assert offenders == {}


def test_docker_compose_no_longer_defines_streamlit_or_fastapi_dashboard_services():
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8").lower()

    assert "dashboard:" not in compose
    assert "streamlit" not in compose
    assert "uvicorn" not in compose
    assert "dashboard/dockerfile" not in compose
