from django.conf import settings
from django.db import connections
from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_safe
import redis


def _check_database() -> dict[str, str]:
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return {"status": "error"}
    return {"status": "ok"}


def _check_redis() -> dict[str, str]:
    try:
        redis.Redis.from_url(settings.CELERY_BROKER_URL).ping()
    except Exception:
        return {"status": "error"}
    return {"status": "ok"}


@require_safe
def healthcheck(_request: HttpRequest) -> JsonResponse:
    checks = {
        "database": _check_database(),
        "redis": _check_redis(),
    }
    is_healthy = all(check["status"] == "ok" for check in checks.values())
    return JsonResponse(
        {
            "status": "ok" if is_healthy else "degraded",
            "checks": checks,
        },
        status=200 if is_healthy else 503,
    )
