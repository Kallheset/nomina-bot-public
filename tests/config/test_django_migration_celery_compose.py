from pathlib import Path
import subprocess
import os
import pytest
import shutil

from django.conf import settings
from nomina.config.env import celery_settings_from_env


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_celery_settings_default_to_compose_redis_service():
    assert celery_settings_from_env({}) == {
        "broker_url": "redis://redis:6379/0",
        "result_backend": "redis://redis:6379/0",
    }


def test_celery_settings_allow_independent_broker_and_backend_overrides():
    assert celery_settings_from_env(
        {
            "CELERY_BROKER_URL": "redis://broker.example:6379/1",
            "CELERY_RESULT_BACKEND": "redis://backend.example:6379/2",
        }
    ) == {
        "broker_url": "redis://broker.example:6379/1",
        "result_backend": "redis://backend.example:6379/2",
    }


def test_docker_compose_defines_redis_and_celery_worker_services():
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert "redis:" in compose
    assert "image: redis:7-alpine" in compose
    assert "celery:" in compose
    assert (
        "celery -A nomina.config worker --loglevel=info "
        "--concurrency=${CELERY_WORKER_CONCURRENCY:-4}"
    ) in compose
    assert "condition: service_healthy" in compose


def test_docker_image_no_longer_installs_a_scraping_browser():
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    requirements = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")

    assert "playwright" not in dockerfile.lower()
    assert "playwright" not in requirements.lower()


def test_docker_compose_defines_separate_celery_beat_service():
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert "celery-beat:" in compose
    assert "celery -A nomina.config beat --loglevel=info" in compose
    assert "--schedule=/tmp/celerybeat-schedule" in compose
    assert "restart: unless-stopped" in compose
    assert compose.count("CELERY_BROKER_URL:") >= 2
    assert compose.count("CELERY_RESULT_BACKEND:") >= 2


def test_docker_compose_runs_the_telegram_bot_in_polling_mode():
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert "  bot:\n" in compose
    assert "django-admin run_bot" in compose
    # run_bot exits cleanly when a webhook is configured; on-failure keeps it stopped.
    assert "restart: on-failure" in compose


def test_celery_tasks_use_persistent_delivery_mode():
    assert settings.CELERY_TASK_DEFAULT_DELIVERY_MODE == "persistent"


def test_docker_compose_app_has_runtime_healthcheck():
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert "healthcheck:" in compose
    assert "http://127.0.0.1:8000/health/" in compose
    assert "python -c" in compose
    assert "redis:" in compose
    assert compose.count("condition: service_healthy") >= 3


def test_env_example_documents_celery_redis_settings():
    env_example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")

    assert "CELERY_BROKER_URL=" in env_example
    assert "CELERY_RESULT_BACKEND=" in env_example
    assert "CELERY_WORKER_CONCURRENCY=4" in env_example


@pytest.mark.skipif(
    os.environ.get("GITHUB_ACTIONS") == "true" or not shutil.which("docker"),
    reason="Requires local docker compose",
)
def test_running_celery_container_uses_configured_concurrency():
    container_id = subprocess.run(
        ["docker", "compose", "ps", "-q", "celery"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    assert container_id, "Celery service must be running for runtime verification"

    command = subprocess.run(
        ["docker", "inspect", container_id, "--format", "{{json .Config.Cmd}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    logs = subprocess.run(
        ["docker", "logs", "--tail", "120", container_id],
        check=True,
        capture_output=True,
        text=True,
    )
    combined_logs = logs.stdout + logs.stderr

    assert "--concurrency=4" in command
    assert "concurrency: 4" in combined_logs
