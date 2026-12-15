"""TomTom provider boundary: Search Geocode v2 and Routing v1 calculateRoute.

This module owns the API key. It never logs or returns credential-bearing URLs, and
it maps every upstream failure to a ProviderError with a sanitized message.
Responses are not persisted (licence terms unconfirmed; docs/api-feasibility.md C-T).
"""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import httpx
from django.conf import settings

from routing.services.budget import tomtom_budget, upstream_slots
from routing.services.live import LIVE_DISABLED_CODE, LIVE_DISABLED_MESSAGE, live_enabled

logger = logging.getLogger(__name__)

API_HOST = "https://api.tomtom.com"
ROUTING_PATH = "/routing/1/calculateRoute"
GEOCODE_PATH = "/search/2/geocode"

GEOCODE_TIMEOUT = httpx.Timeout(8.0, connect=4.0)
ROUTING_TIMEOUT = httpx.Timeout(20.0, connect=4.0)
MAX_ATTEMPTS = 2  # one retry, transient failures only
MAX_RETRY_AFTER_S = 2.0  # wait for Retry-After only if short; otherwise surface 503

_SECRET_PARAMS = {"key", "apikey", "api_key"}


class ProviderConfigError(RuntimeError):
    """A provider credential is missing. The message never contains secrets."""


class ProviderError(RuntimeError):
    """Sanitized upstream failure. ``code`` is a stable application error code."""

    def __init__(self, code: str, message: str, *, retry_after_s: float | None = None):
        super().__init__(message)
        self.code = code
        self.retry_after_s = retry_after_s


class NoRouteFoundError(ProviderError):
    def __init__(self):
        super().__init__("no_route", "No truck route was found between these locations.")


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


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:
        return None


def _error_code(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    detailed = body.get("detailedError") if isinstance(body, dict) else None
    if isinstance(detailed, dict):
        return str(detailed.get("code", ""))
    return ""


class TomTomClient:
    """Thin synchronous client. ``transport`` is injectable for tests."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._api_key = api_key if api_key is not None else get_api_key()
        self._client = httpx.Client(base_url=API_HOST, transport=transport)
        self._sleep = sleep

    # -- transport ------------------------------------------------------------------
    def _get_json(
        self, path: str, params: list[tuple[str, str]], timeout: httpx.Timeout, op: str
    ) -> dict[str, Any]:
        if not live_enabled():
            raise ProviderError(LIVE_DISABLED_CODE, LIVE_DISABLED_MESSAGE)
        query = [*params, ("key", self._api_key)]
        last_error: ProviderError | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            # Every physical attempt (retries included) spends the server-wide budget.
            if not tomtom_budget(op).try_reserve(1):
                logger.warning("tomtom %s budget exhausted", op)
                raise ProviderError(
                    "provider_budget_exhausted",
                    "This server's routing allowance is used up for now. Try again later, "
                    "or explore the Demo scenario, which needs no provider calls.",
                )
            started = time.monotonic()
            try:
                with upstream_slots("tomtom").slot():
                    response = self._client.get(path, params=query, timeout=timeout)
            except TimeoutError as exc:
                raise ProviderError(
                    "provider_unavailable", "The server is busy. Try again in a moment."
                ) from exc
            except httpx.TimeoutException:
                last_error = ProviderError("provider_timeout", "The routing provider timed out.")
                logger.warning("tomtom %s timeout (attempt %d)", op, attempt)
                continue
            except httpx.HTTPError:
                last_error = ProviderError(
                    "provider_unavailable", "The routing provider could not be reached."
                )
                logger.warning("tomtom %s connection error (attempt %d)", op, attempt)
                continue

            elapsed_ms = round((time.monotonic() - started) * 1000)
            logger.info("tomtom %s %s -> %d in %d ms", op, path, response.status_code, elapsed_ms)
            status = response.status_code

            if status == 200:
                try:
                    body = response.json()
                except ValueError as exc:
                    raise ProviderError(
                        "provider_invalid_response", "The routing provider returned invalid data."
                    ) from exc
                if not isinstance(body, dict):
                    raise ProviderError(
                        "provider_invalid_response", "The routing provider returned invalid data."
                    )
                return body
            if status == 400:
                if _error_code(response) == "NO_ROUTE_FOUND":
                    raise NoRouteFoundError()
                raise ProviderError(
                    "provider_rejected_request", "The routing provider rejected the request."
                )
            if status in (401, 403):
                # TomTom signals both bad keys and exhausted allowances with 403. Neither
                # is retryable; the message stays generic so nothing internal leaks.
                raise ProviderError(
                    "provider_auth_failed",
                    "The routing provider refused the server's credentials or allowance.",
                )
            if status == 429:
                retry_after = _retry_after_seconds(response)
                last_error = ProviderError(
                    "provider_rate_limited",
                    "The routing provider's request limit was reached. Try again shortly.",
                    retry_after_s=retry_after,
                )
                if attempt < MAX_ATTEMPTS and retry_after is not None:
                    if retry_after <= MAX_RETRY_AFTER_S:
                        self._sleep(retry_after)
                        continue
                raise last_error
            if status >= 500:
                last_error = ProviderError(
                    "provider_unavailable", "The routing provider is temporarily unavailable."
                )
                if attempt < MAX_ATTEMPTS:
                    self._sleep(0.5)
                continue
            raise ProviderError(
                "provider_rejected_request", "The routing provider rejected the request."
            )
        assert last_error is not None
        raise last_error

    # -- operations ----------------------------------------------------------------
    def geocode(self, query: str, *, limit: int, country_set: str = "US") -> dict[str, Any]:
        path = f"{GEOCODE_PATH}/{quote(query, safe='')}.json"
        params = [("countrySet", country_set), ("limit", str(limit))]
        return self._get_json(path, params, GEOCODE_TIMEOUT, "geocode")

    def calculate_route(
        self,
        *,
        origin: tuple[float, float],
        destination: tuple[float, float],
        departure_at_utc: datetime,
        vehicle_weight_kg: int,
        axles: int,
        max_alternatives: int = 2,
    ) -> dict[str, Any]:
        locations = f"{origin[0]:.6f},{origin[1]:.6f}:{destination[0]:.6f},{destination[1]:.6f}"
        params = build_route_params(
            departure_at_utc=departure_at_utc,
            vehicle_weight_kg=vehicle_weight_kg,
            axles=axles,
            max_alternatives=max_alternatives,
        )
        return self._get_json(f"{ROUTING_PATH}/{locations}/json", params, ROUTING_TIMEOUT, "route")


def build_route_params(
    *, departure_at_utc: datetime, vehicle_weight_kg: int, axles: int, max_alternatives: int
) -> list[tuple[str, str]]:
    """Parameters verified live in G0.1-B against Routing API v1 documentation."""
    return [
        ("travelMode", "truck"),
        ("vehicleCommercial", "true"),
        ("vehicleWeight", str(vehicle_weight_kg)),
        ("vehicleNumberOfAxles", str(axles)),
        ("maxAlternatives", str(max_alternatives)),
        ("departAt", departure_at_utc.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")),
        ("traffic", "true"),
        ("routeRepresentation", "polyline"),
        ("extendedRouteRepresentation", "distance"),
        ("extendedRouteRepresentation", "travelTime"),
        ("sectionType", "travelMode"),
        ("computeTravelTimeFor", "all"),
    ]
