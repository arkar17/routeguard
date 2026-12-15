"""Server-side switch for live provider access (TomTom, Open-Meteo).

When ROUTEGUARD_LIVE_PROVIDERS is false, live endpoints refuse requests before any
throttle or provider work, and the provider clients themselves refuse to send requests
(defence in depth). The demo endpoints never use providers and stay available.
"""

from django.conf import settings

LIVE_DISABLED_CODE = "live_disabled"
LIVE_DISABLED_MESSAGE = (
    "Live planning is turned off on this hosted demo because permission to use the routing "
    "and weather providers publicly is not yet confirmed. The Demo scenario (simulated "
    "data) shows every feature."
)


def live_enabled() -> bool:
    return bool(getattr(settings, "ROUTEGUARD_LIVE_PROVIDERS", True))
