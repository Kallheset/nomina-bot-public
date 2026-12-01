from pathlib import Path
from urllib.parse import urlparse

import environ
from django.core.exceptions import ImproperlyConfigured

from nomina.config.env import (
    celery_settings_from_env,
    django_database_url_from_env,
    parse_csv_env,
)
from nomina.config.logging import configure_logging, configure_sentry


BASE_DIR = Path(__file__).resolve().parents[2]

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
)
environ.Env.read_env(BASE_DIR / ".env")

# Use an insecure local-only fallback when debugging; production requires its own key.
DEBUG = env.bool("DJANGO_DEBUG", default=False)
_default_secret = "unsafe-dev-secret-key" if DEBUG else environ.Env.NOTSET
SECRET_KEY = env("DJANGO_SECRET_KEY", default=_default_secret)
SECRET_TOKEN = env("SECRET_TOKEN", default="")
if not DEBUG:
    if not SECRET_KEY or not SECRET_KEY.strip():
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required and cannot be empty.")
    if SECRET_TOKEN and SECRET_KEY == SECRET_TOKEN:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must not match SECRET_TOKEN.")

TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN", default="")
WEBHOOK_URL = env("WEBHOOK_URL", default="")
ALLOWED_HOSTS = parse_csv_env(
    env("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1")
)

SECURE_HSTS_SECONDS = (
    0 if DEBUG else env.int("DJANGO_SECURE_HSTS_SECONDS", default=3600)
)
SECURE_HSTS_INCLUDE_SUBDOMAINS = (
    False if DEBUG else env.bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False)
)
SECURE_HSTS_PRELOAD = (
    False if DEBUG else env.bool("DJANGO_SECURE_HSTS_PRELOAD", default=False)
)

if not DEBUG and (TELEGRAM_BOT_TOKEN or WEBHOOK_URL) and not SECRET_TOKEN:
    raise ImproperlyConfigured(
        "SECRET_TOKEN is required when the Telegram integration is configured."
    )

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "nomina.core",
    "nomina.bot",
    "nomina.dashboard",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "nomina.core.middleware.ObservabilityContextMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "nomina.dashboard.middleware.HtmxToastMessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "nomina.config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "nomina" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

WSGI_APPLICATION = "nomina.config.wsgi.application"
ASGI_APPLICATION = "nomina.config.asgi.application"

raw_db_url_val = env("DATABASE_URL", default="")
if not DEBUG:
    if not raw_db_url_val:
        raise ImproperlyConfigured("DATABASE_URL setting is missing or empty.")

    if raw_db_url_val == "postgresql://postgres:postgres@db:5432/nomina_bot":
        raise ImproperlyConfigured(
            "DATABASE_URL cannot be the default dev URL in production."
        )

    normalized_val = django_database_url_from_env(raw_db_url_val)
    try:
        parsed = urlparse(normalized_val)
    except Exception as e:
        raise ImproperlyConfigured(f"DATABASE_URL is not a valid URL: {e}")

    username = parsed.username or ""
    password = parsed.password or ""

    weak_passwords = {"postgres", "password", "admin", "123456"}
    if password.lower() in weak_passwords:
        raise ImproperlyConfigured(f"DATABASE_URL uses a weak password: '{password}'")

    if username and password == username:
        raise ImproperlyConfigured(
            "DATABASE_URL password matches the username, which is a weak password."
        )

raw_database_url = django_database_url_from_env(
    raw_db_url_val
    if raw_db_url_val
    else "postgresql://postgres:postgres@db:5432/nomina_bot"
)
DATABASES = {"default": env.db_url_config(raw_database_url)}

LANGUAGE_CODE = "es-ar"
# The rider works in Spain; Django also sets the process TZ, so date.today()
# (screenshot dates, /hoy) follows this zone.
TIME_ZONE = "Europe/Madrid"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "/auth/login/"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGOUT_REDIRECT_URL = "/auth/login/"

# Sync integration credentials are loaded from the environment only. Validation
# happens at the sync-service boundary so unrelated Django commands can start.
SYNC_USERNAME = env("SYNC_USERNAME", default="")
IMAP_HOST = env("IMAP_HOST", default="")
IMAP_PORT = env.int("IMAP_PORT", default=993)
IMAP_USERNAME = env("IMAP_USERNAME", default="")
IMAP_PASSWORD = env("IMAP_PASSWORD", default="")
IMAP_FLIITS_SENDER_DOMAIN = env("IMAP_FLIITS_SENDER_DOMAIN", default="fliits.com")
IMAP_TRUSTED_AUTHSERV_ID = env("IMAP_TRUSTED_AUTHSERV_ID", default="mx.google.com")

_celery_settings = celery_settings_from_env(env.ENVIRON)
CELERY_BROKER_URL = _celery_settings["broker_url"]
CELERY_RESULT_BACKEND = _celery_settings["result_backend"]
CELERY_TASK_DEFAULT_DELIVERY_MODE = "persistent"
# Beat schedules (17:35 sync, Monday 10:00 reports) follow the rider's clock.
CELERY_TIMEZONE = TIME_ZONE

LLM_PARSER_ENABLED = env.bool("LLM_PARSER_ENABLED", default=True)
LLM_BASE_URL = env("LLM_BASE_URL", default="http://ollama:11434/v1")
LLM_API_KEY = env("LLM_API_KEY", default="ollama")
LLM_MODEL = env("LLM_MODEL", default="llama3.1:8b")
# Vision-capable model for FLiiTS app screenshots; empty disables the feature.
LLM_VISION_MODEL = env("LLM_VISION_MODEL", default="")
# Longest image side sent to the vision model; smaller is faster on local models.
LLM_VISION_MAX_SIDE = env.int("LLM_VISION_MAX_SIDE", default=1024)
LLM_TIMEOUT_SECONDS = env.int("LLM_TIMEOUT_SECONDS", default=45)
SENTRY_DSN = env("SENTRY_DSN", default="")

LOGGING = configure_logging(debug=DEBUG)
configure_sentry(dsn=SENTRY_DSN, debug=DEBUG)

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
