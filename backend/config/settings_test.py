"""Test settings: deterministic, no real credentials, no live API calls.

Environment is set *before* importing the base settings, and because the base
settings load ``.env`` with ``override=False``, the real TomTom key is never read.
"""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-insecure-secret-key-not-for-production")
os.environ["TOMTOM_API_KEY"] = ""

from config.settings import *  # noqa: E402,F403
from config.settings import REST_FRAMEWORK as _BASE_REST_FRAMEWORK  # noqa: E402

# Throttling is exercised explicitly in tests; keep it out of unrelated tests' way.
REST_FRAMEWORK = {
    **_BASE_REST_FRAMEWORK,
    "DEFAULT_THROTTLE_RATES": {
        "geocode": "1000/min",
        "plan": "1000/min",
        "demo": "1000/min",
        "corridor": "1000/min",
    },
}
