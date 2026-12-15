from django.conf import settings

from routing.domain.units import REFERENCE_VEHICLE, lb_to_kg, meters_to_miles
from routing.services.tomtom import ProviderConfigError, get_api_key, redact_url


def test_timezone_is_utc():
    assert settings.TIME_ZONE == "UTC"
    assert settings.USE_TZ is True


def test_no_database_or_auth_apps():
    # Django fills an empty DATABASES with its "dummy" backend once connections are touched.
    engines = {db.get("ENGINE") for db in settings.DATABASES.values()}
    assert engines <= {"django.db.backends.dummy"}
    assert "django.contrib.admin" not in settings.INSTALLED_APPS
    assert "django.contrib.auth" not in settings.INSTALLED_APPS


def test_api_renders_json_only():
    assert settings.REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"] == [
        "rest_framework.renderers.JSONRenderer"
    ]


def test_missing_tomtom_key_raises_without_secret(settings):
    settings.TOMTOM_API_KEY = ""
    try:
        get_api_key()
    except ProviderConfigError as exc:
        assert "not configured" in str(exc)
    else:
        raise AssertionError("expected ProviderConfigError")


def test_redact_url_masks_key():
    url = "https://api.tomtom.com/search/2/geocode/x.json?key=abc123&limit=5"
    redacted = redact_url(url)
    assert "abc123" not in redacted
    assert "key=REDACTED" in redacted and "limit=5" in redacted


def test_unit_conversions_are_exact():
    assert lb_to_kg(1) == 0.45359237
    assert meters_to_miles(1609.344) == 1.0


def test_reference_vehicle_weight_mapping():
    assert REFERENCE_VEHICLE.combined_weight_kg(20_000) == 24_948  # 55,000 lb
    assert REFERENCE_VEHICLE.exceeds_gross_limit(45_000) is False  # exactly 80,000 lb
    assert REFERENCE_VEHICLE.exceeds_gross_limit(45_001) is True


def test_production_mode_requires_secret_key():
    """With DEBUG off and no DJANGO_SECRET_KEY, settings must refuse to load."""
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}
    env.update({"DJANGO_SECRET_KEY": "", "DJANGO_DEBUG": "false"})
    result = subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        env=env,
        capture_output=True,
        text=True,
        cwd=settings.BASE_DIR,
    )
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY must be set" in result.stderr


def test_tests_never_see_real_tomtom_key():
    assert settings.TOMTOM_API_KEY == ""
