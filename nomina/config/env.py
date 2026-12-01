from collections.abc import Mapping, Sequence


def parse_csv_env(value: str | None, default: Sequence[str] | None = None) -> list[str]:
    entries = [entry.strip() for entry in (value or "").split(",")]
    parsed = [entry for entry in entries if entry]
    if parsed:
        return parsed
    return list(default or [])


def django_database_url_from_env(database_url: str) -> str:
    return database_url.replace("postgresql+asyncpg://", "postgresql://", 1).replace(
        "postgresql+psycopg://", "postgresql://", 1
    )


def celery_settings_from_env(env: Mapping[str, str]) -> dict[str, str]:
    default_redis_url = "redis://redis:6379/0"
    return {
        "broker_url": env.get("CELERY_BROKER_URL", default_redis_url),
        "result_backend": env.get("CELERY_RESULT_BACKEND", default_redis_url),
    }
