"""Django settings for the RouteGuard API.

Configuration comes from environment variables. In local development they are
loaded from ``backend/.env``, which is git-ignored. Nothing here needs a database.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key
from dotenv import load_dotenv

from config.static import add_headers as add_static_headers

BASE_DIR = Path(__file__).resolve().parent.parent

# Real environment variables always take precedence over the .env file.
load_dotenv(BASE_DIR / ".env", override=False)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", default=False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is false.")
    # Development only: a throwaway key per process. No sessions or signing depend on it.
    SECRET_KEY = get_random_secret_key()

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
# Render sets the service's own onrender.com host name at runtime (documented default
# variable), so the deployed host is allowed without guessing it before the service exists.
if RENDER_HOST := os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip():
    ALLOWED_HOSTS.append(RENDER_HOST)

if not DEBUG:
    # Refuse unsafe production configuration at startup rather than serving with it.
    if len(SECRET_KEY) < 32:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be at least 32 characters.")
    if "*" in ALLOWED_HOSTS:
        raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must list explicit host names.")

# Provider credentials: server-side only, never serialised into responses.
TOMTOM_API_KEY = os.environ.get("TOMTOM_API_KEY", "").strip()
# Weather provider for live planning: "open_meteo" (default, no key) or "weatherapi"
# (WeatherAPI.com; key server-side only, like the TomTom key).
ROUTEGUARD_WEATHER_PROVIDER = os.environ.get("ROUTEGUARD_WEATHER_PROVIDER", "open_meteo").strip()
if ROUTEGUARD_WEATHER_PROVIDER not in ("open_meteo", "weatherapi"):
    raise ImproperlyConfigured("ROUTEGUARD_WEATHER_PROVIDER must be open_meteo or weatherapi.")
WEATHERAPI_API_KEY = os.environ.get("WEATHERAPI_API_KEY", "").strip()

INSTALLED_APPS = [
    "django.contrib.staticfiles",
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Serves the built React app; static files use WhiteNoise's precompressed copies and
    # never reach the middleware below.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # Compresses API JSON (route geometry, corridor arrays). Responses hold no secrets and
    # no CSRF tokens or sessions exist, so BREACH-style attacks have nothing to recover.
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

# Stateless service: no database is used (see docs/decisions.md D-12).
DATABASES: dict = {}

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "routing.api.errors.api_exception_handler",
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# Production: Django serves the Vite build (same origin as /api). In development the Vite
# dev server is used instead and this directory may not exist.
FRONTEND_DIST = Path(
    os.environ.get("ROUTEGUARD_FRONTEND_DIST", BASE_DIR.parent / "frontend" / "dist")
)
WHITENOISE_ROOT = FRONTEND_DIST
WHITENOISE_INDEX_FILE = True  # "/" -> index.html
# Vite's hashed assets never change: cache for a year. Everything else (index.html,
# favicon) gets WhiteNoise's short default and is revalidated (see add_headers below).
WHITENOISE_IMMUTABLE_FILE_TEST = r"^/assets/.+-[A-Za-z0-9_-]{8}\.(?:js|mjs|css)$"
WHITENOISE_ADD_HEADERS_FUNCTION = add_static_headers

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
# Behind a TLS-terminating proxy (Render): trust its X-Forwarded-Proto only when told to.
if env_bool("DJANGO_SECURE_PROXY_SSL_HEADER"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT")
SECURE_REDIRECT_EXEMPT = [r"^api/health$"]  # platform health checks may use plain HTTP

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    # httpx logs full request URLs (including the provider key) at INFO. Never enable.
    "loggers": {
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
    },
}


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    try:
        return int(value) if value else default
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be an integer.") from exc


# Abuse protection for endpoints that spend provider quota (in-memory, per client IP).
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {
    "geocode": os.environ.get("ROUTEGUARD_RATE_GEOCODE", "60/min"),
    "plan": os.environ.get("ROUTEGUARD_RATE_PLAN", "10/min"),
    "demo": os.environ.get("ROUTEGUARD_RATE_DEMO", "60/min"),
    "corridor": os.environ.get("ROUTEGUARD_RATE_CORRIDOR", "6/min"),
}
# Client identity for throttling. DRF otherwise trusts any client-sent X-Forwarded-For,
# which lets a client bypass per-IP limits by spoofing it. 0 = use REMOTE_ADDR only; set to
# the exact number of trusted reverse proxies in front of the app (see docs/deployment.md).
REST_FRAMEWORK["NUM_PROXIES"] = env_int("DJANGO_NUM_PROXIES", 0)

# Server-wide upstream budgets shared by all clients (routing/services/budget.py).
# Keys are window lengths in seconds. Defaults stay well inside the providers' published
# free allowances (docs/provider-terms.md); 0 disables a window.
ROUTEGUARD_BUDGETS = {
    "tomtom_route": {86_400: env_int("ROUTEGUARD_TOMTOM_ROUTE_PER_DAY", 300)},
    "tomtom_geocode": {86_400: env_int("ROUTEGUARD_TOMTOM_GEOCODE_PER_DAY", 80)},
    "openmeteo_locations": {
        60: env_int("ROUTEGUARD_OPENMETEO_LOCATIONS_PER_MINUTE", 400),
        3_600: env_int("ROUTEGUARD_OPENMETEO_LOCATIONS_PER_HOUR", 2_500),
        86_400: env_int("ROUTEGUARD_OPENMETEO_LOCATIONS_PER_DAY", 5_000),
    },
    # WeatherAPI.com: one request per location. Free plan: 100,000 calls per month
    # (about 3,200 per day); a Chicago-Nashville trip plus its corridor uses about 270.
    "weatherapi_requests": {
        60: env_int("ROUTEGUARD_WEATHERAPI_REQUESTS_PER_MINUTE", 600),
        3_600: env_int("ROUTEGUARD_WEATHERAPI_REQUESTS_PER_HOUR", 1_500),
        86_400: env_int("ROUTEGUARD_WEATHERAPI_REQUESTS_PER_DAY", 3_000),
    },
}
# Live provider access. Set false to serve only the provider-free demo (fail-closed).
ROUTEGUARD_LIVE_PROVIDERS = env_bool("ROUTEGUARD_LIVE_PROVIDERS", True)
ROUTEGUARD_UPSTREAM_CONCURRENCY = env_int("ROUTEGUARD_UPSTREAM_CONCURRENCY", 4)
ROUTEGUARD_WEATHERAPI_CONCURRENCY = env_int("ROUTEGUARD_WEATHERAPI_CONCURRENCY", 8)

# Hard request-body ceiling (the corridor endpoint enforces a tighter 600 KB limit).
DATA_UPLOAD_MAX_MEMORY_SIZE = 1_000_000
