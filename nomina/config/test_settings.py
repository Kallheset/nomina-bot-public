import os

# Production settings require their own DJANGO_SECRET_KEY outside DEBUG; tests
# (CI has no .env) get a throwaway one that differs from SECRET_TOKEN.
os.environ.setdefault("DJANGO_SECRET_KEY", "django-test-only-secret-key")

from nomina.config.settings import *  # noqa: E402,F401,F403
from nomina.config.settings import env  # noqa: E402
from urllib.parse import urlparse
from django.core.exceptions import ImproperlyConfigured
from nomina.config.env import django_database_url_from_env

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

use_postgres = os.environ.get("USE_POSTGRES_TESTS", "").lower() in ("true", "1", "yes")
test_db_url = os.environ.get("TEST_DATABASE_URL", "")

# Validate TEST_DATABASE_URL if provided
if test_db_url:
    normalized_url = django_database_url_from_env(test_db_url)
    try:
        parsed = urlparse(normalized_url)
    except Exception as e:
        raise ImproperlyConfigured(f"Invalid test database URL: {e}")
    db_name = parsed.path.lstrip("/")
    if not db_name.startswith("test_"):
        raise ImproperlyConfigured(
            f"Database name '{db_name}' in test database URL must start with 'test_' to prevent accidental data loss."
        )

is_docker = os.path.exists("/.dockerenv")
should_use_postgres = False

if use_postgres:
    should_use_postgres = True
elif test_db_url:
    normalized_url = django_database_url_from_env(test_db_url)
    try:
        parsed = urlparse(normalized_url)
        hostname = parsed.hostname
    except Exception:
        hostname = ""
    # On the host (non-docker), default to SQLite if the test db host is 'db' (unless USE_POSTGRES_TESTS is explicitly requested)
    if hostname != "db" or is_docker:
        should_use_postgres = True

if should_use_postgres:
    url_to_use = test_db_url or os.environ.get("DATABASE_URL", "")
    if not url_to_use:
        url_to_use = "postgresql://postgres:postgres@db:5432/test_nomina_bot"

    normalized_url = django_database_url_from_env(url_to_use)
    try:
        parsed = urlparse(normalized_url)
    except Exception as e:
        raise ImproperlyConfigured(f"Invalid test database URL: {e}")

    db_name = parsed.path.lstrip("/")
    if not db_name.startswith("test_"):
        raise ImproperlyConfigured(
            f"Database name '{db_name}' in test database URL must start with 'test_' to prevent accidental data loss."
        )

    DATABASES = {"default": env.db_url_config(normalized_url)}
    DATABASES["default"]["TEST"] = {"NAME": db_name}

SECRET_TOKEN = "test-secret"
SECRET_KEY = "test-secret"

# Tests do not run collectstatic, so avoid WhiteNoise requiring STATIC_ROOT.
WHITENOISE_AUTOREFRESH = True

# Unit and integration tests exercise HTTP request behavior without TLS redirects.
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
