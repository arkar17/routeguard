"""Test settings: deterministic, no real credentials, no live API calls.

Environment is set *before* importing the base settings, and because the base
settings load ``.env`` with ``override=False``, the real TomTom key is never read.
"""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-insecure-secret-key-not-for-production")
os.environ["TOMTOM_API_KEY"] = ""

from config.settings import *  # noqa: E402,F403
