from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_FILE = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"
README_FILE = PROJECT_ROOT / "README.md"


def _workflow_content() -> str:
    return WORKFLOW_FILE.read_text(encoding="utf-8")


def test_ci_workflow_runs_for_pull_requests_and_main_pushes():
    workflow = _workflow_content()

    assert "pull_request:" in workflow
    assert "push:" in workflow
    assert "branches: [main, master]" in workflow


def test_ci_workflow_provisions_postgres_for_django_tests():
    workflow = _workflow_content()

    assert "image: postgres:15" in workflow
    assert "POSTGRES_DB: test_nomina_bot" in workflow
    assert 'USE_POSTGRES_TESTS: "true"' in workflow
    assert (
        "TEST_DATABASE_URL: postgresql://postgres:postgres@localhost:5432/test_nomina_bot"
        in workflow
    )


def test_ci_workflow_enforces_ruff_before_pytest_coverage():
    workflow = _workflow_content()

    lint_position = workflow.index("ruff check .")
    format_position = workflow.index("ruff format --check .")
    pytest_position = workflow.index("pytest --cov=nomina")

    assert lint_position < pytest_position
    assert format_position < pytest_position
    assert "--cov-fail-under=80" in workflow
    assert 'coverage.txt >> "$GITHUB_STEP_SUMMARY"' in workflow


def test_readme_documents_github_actions_ci_contract():
    readme = README_FILE.read_text(encoding="utf-8")

    assert "GitHub Actions" in readme
    assert "PostgreSQL 15" in readme
    assert "ruff check ." in readme
    assert "ruff format --check ." in readme
    assert "--cov-fail-under=80" in readme
