"""TomTom provider boundary. HTTP clients arrive in G2; this module owns the key."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.conf import settings

ROUTING_BASE_URL = "https://api.tomtom.com/routing/1/calculateRoute"
GEOCODE_BASE_URL = "https://api.tomtom.com/search/2/geocode"

_SECRET_PARAMS = {"key", "apikey", "api_key"}


class ProviderConfigError(RuntimeError):
    """Raised when a provider credential is missing. The message never contains secrets."""


def get_api_key() -> str:
    key = settings.TOMTOM_API_KEY
    if not key:
        raise ProviderConfigError("TOMTOM_API_KEY is not configured on the server.")
    return key


def redact_url(url: str) -> str:
    """Return ``url`` with credential query parameters masked, safe for logs."""
    parts = urlsplit(url)
    query = [
        (k, "REDACTED" if k.lower() in _SECRET_PARAMS else v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(query=urlencode(query)))
