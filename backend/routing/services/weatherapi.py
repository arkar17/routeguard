"""WeatherAPI.com Forecast API client (https://www.weatherapi.com/docs/forecast-api/).

Same interface and normalized output (``HourlySeries``) as the Open-Meteo client, so the
risk engine, checkpoint matching, ranking and corridor are shared. Selected with
``ROUTEGUARD_WEATHER_PROVIDER=weatherapi``; the key (``WEATHERAPI_API_KEY``) stays on the
server and is never logged.

Field semantics, verified against live free-plan responses on 2026-12-16:
- One request per location (``q=lat,lon``); ``days=3`` is the free-plan limit. The 72 hourly
  records start at the location's local midnight, so at least 49 hours from the current
  hour are always covered. ``time_epoch`` is UTC; records are exactly 3,600 s apart.
- ``wind_mph`` is the hourly 10 m wind (the docs call it "maximum wind speed"; values run at
  0.8-1.1x Open-Meteo's sustained 10 m wind). ``gust_mph`` is the gust.
- ``precip_mm`` is TOTAL precipitation including snow water equivalent (every snow hour
  has precip_mm > 0, about 1.4 mm per cm of snow). It is used as rainfall, an upper bound:
  liquid rain alone is not provided, and risk is never understated.
- ``snow_cm`` is snow depth for the hour (hourly values sum to the day's totalsnow_cm).
- Whether an hourly amount covers the hour before or after its timestamp is not
  documented. RouteGuard's record T covers (T-1h, T], so it takes the larger of the
  provider's values stamped T-1h and T: correct under either labelling, never lower.
  The first record has no predecessor and is left unknown.
"""

import logging
import math
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
from django.conf import settings

from routing.domain.weather import (
    LIQUID_TO_INCH,
    SNOW_TO_INCH,
    HourlySeries,
    WeatherDataError,
    convert,
)
from routing.services.budget import _get, upstream_slots, weatherapi_budget, weatherapi_cooldown
from routing.services.live import LIVE_DISABLED_CODE, live_enabled
from routing.services.openmeteo import (
    WeatherBudgetExceeded,
    WeatherFetchResult,
    ceil_hour,
    floor_hour,
)

logger = logging.getLogger(__name__)

FORECAST_URL = "https://api.weatherapi.com/v1/forecast.json"
ATTRIBUTION = "Powered by WeatherAPI.com"
ATTRIBUTION_URL = "https://www.weatherapi.com/"
VARIABLES = ("wind_mph", "gust_mph", "precip_mm", "snow_cm")
FORECAST_DAYS = 3  # free plan
MAX_LOCATIONS_PER_REQUEST_SET = 1_200  # same per-trip ceiling as Open-Meteo
TIMEOUT = httpx.Timeout(10.0, connect=4.0)
MAX_ATTEMPTS = 2  # one retry for timeouts and 5xx
DEFAULT_COOLDOWN_S = 60.0
QUOTA_COOLDOWN_S = 3_600.0  # 403 code 2007: monthly quota used up
CACHE_TTL_S = 15 * 60
CACHE_MAX_ENTRIES = 3_000
GRID_TOLERANCE_DEG = 0.5
HOUR = 3_600


class _ForecastCache:
    """Short-lived, bounded in-process cache of parsed 72-hour series, keyed by the
    requested coordinate. Saves provider calls when trips or corridor cells repeat."""

    def __init__(self):
        self._lock = threading.Lock()
        self._items: dict[tuple[float, float], tuple[float, dict]] = {}

    def get(self, key, now: float):
        with self._lock:
            item = self._items.get(key)
            if item and now - item[0] < CACHE_TTL_S:
                return item[1]
            self._items.pop(key, None)
            return None

    def put(self, key, value: dict, now: float) -> None:
        with self._lock:
            if len(self._items) >= CACHE_MAX_ENTRIES:
                oldest = sorted(self._items, key=lambda k: self._items[k][0])
                for k in oldest[: CACHE_MAX_ENTRIES // 10]:
                    del self._items[k]
            self._items[key] = (now, value)


def _cache() -> _ForecastCache:
    return _get("weatherapi_cache", _ForecastCache)


class WeatherApiClient:
    attribution = ATTRIBUTION
    attribution_url = ATTRIBUTION_URL
    variable_count = len(VARIABLES)

    def __init__(
        self,
        *,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._key = (api_key if api_key is not None else settings.WEATHERAPI_API_KEY).strip()
        self._client = httpx.Client(transport=transport, timeout=TIMEOUT)
        self._sleep = sleep
        self._now = now

    def fetch(
        self, locations: Sequence[tuple[float, float]], etas: Sequence[datetime]
    ) -> WeatherFetchResult:
        now = self._now()
        result = WeatherFetchResult([None] * len(locations), None, None, now)

        def fail_all(code: str) -> WeatherFetchResult:
            result.failed_locations = len(locations)
            result.errors.append(code)
            return result

        if len(locations) > MAX_LOCATIONS_PER_REQUEST_SET:
            raise WeatherBudgetExceeded(
                f"{len(locations)} forecast locations exceed the per-trip budget of "
                f"{MAX_LOCATIONS_PER_REQUEST_SET}."
            )
        if not etas:
            return fail_all("outside_forecast_horizon")
        start = floor_hour(min(etas)) - timedelta(hours=1)
        end = ceil_hour(max(etas))
        result.window_start, result.window_end = start, end
        if not live_enabled():
            return fail_all(LIVE_DISABLED_CODE)
        if not self._key:
            logger.error("weatherapi: WEATHERAPI_API_KEY is not configured")
            return fail_all("weather_not_configured")
        if weatherapi_cooldown().blocked(now.timestamp()):
            logger.warning(
                "weatherapi paused after a refusal (%d locations not sent)", len(locations)
            )
            return fail_all("weather_rate_limited")

        stamp = time.time()
        raw: list[dict | None] = [None] * len(locations)
        misses = []
        for i, loc in enumerate(locations):
            key = (round(loc[0], 4), round(loc[1], 4))
            raw[i] = _cache().get(key, stamp)
            if raw[i] is None:
                misses.append(i)
        # Reserve every uncached request before the first call: refuse rather than half-fetch.
        if misses and not weatherapi_budget().try_reserve(len(misses)):
            logger.warning("weatherapi budget exhausted (%d requests refused)", len(misses))
            return fail_all("weather_budget_exhausted")

        workers = max(1, min(settings.ROUTEGUARD_WEATHERAPI_CONCURRENCY, len(misses) or 1))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(lambda i: self._fetch_one(locations[i]), misses))
        errors = []
        for i, (payload, requests, error) in zip(misses, outcomes, strict=True):
            result.http_requests += requests
            if error:
                errors.append(error)
            if payload is not None:
                raw[i] = payload
                _cache().put((round(locations[i][0], 4), round(locations[i][1], 4)), payload, stamp)
        result.errors.extend(sorted(set(errors)))

        for i, payload in enumerate(raw):
            if payload is None:
                result.failed_locations += 1
                continue
            try:
                result.series[i] = _normalize(payload, locations[i], start, end)
            except WeatherDataError as exc:
                logger.warning("weatherapi location %d rejected: %s", i, exc)
                result.failed_locations += 1
        return result

    # -- one location -----------------------------------------------------------------------
    def _fetch_one(self, point: tuple[float, float]):
        params = {
            "key": self._key,
            "q": f"{point[0]:.4f},{point[1]:.4f}",
            "days": str(FORECAST_DAYS),
            "aqi": "no",
            "alerts": "no",
        }
        requests, error = 0, None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if weatherapi_cooldown().blocked(self._now().timestamp()):
                return None, requests, "weather_rate_limited"
            if attempt > 1 and not weatherapi_budget().try_reserve(1):
                return None, requests, "weather_budget_exhausted"
            requests += 1
            try:
                with upstream_slots("weatherapi").slot():
                    response = self._client.get(FORECAST_URL, params=params)
            except TimeoutError:
                return None, requests, "weather_unavailable"  # no concurrency slot in time
            except httpx.TimeoutException:
                error = "weather_timeout"
                continue
            except httpx.HTTPError:
                error = "weather_unavailable"
                continue
            status = response.status_code
            if status == 200:
                try:
                    return response.json(), requests, None
                except ValueError:
                    return None, requests, "weather_invalid_response"
            code, message = _error(response)
            # The key is a query parameter: log the status and provider code only, never the URL.
            logger.warning("weatherapi %s refused: %s %s", params["q"], status, message or code)
            if status == 429 or code == 2007:
                pause = _retry_after(response)
                if pause is None:
                    pause = QUOTA_COOLDOWN_S if code == 2007 else DEFAULT_COOLDOWN_S
                weatherapi_cooldown().block_until(self._now().timestamp() + min(pause, 86_400))
                return None, requests, "weather_rate_limited"
            if status >= 500:
                error = "weather_unavailable"
                if attempt < MAX_ATTEMPTS:
                    self._sleep(0.5)
                continue
            if code in (2006, 2008, 2009):  # invalid, disabled or not entitled key
                weatherapi_cooldown().block_until(self._now().timestamp() + DEFAULT_COOLDOWN_S)
                return None, requests, "weather_not_configured"
            return None, requests, "weather_rejected_request"  # e.g. 1006 no location
        return None, requests, error


def _error(response: httpx.Response) -> tuple[int | None, str]:
    try:
        err = response.json().get("error") or {}
        return err.get("code"), str(err.get("message", ""))[:200]
    except (ValueError, AttributeError):
        return None, ""


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(1.0, float(response.headers["Retry-After"]))
    except (KeyError, ValueError):
        return None


def _num(value) -> float | None:
    if value is None or isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _normalize(
    payload: dict, requested: tuple[float, float], start: datetime, end: datetime
) -> HourlySeries:
    loc = payload.get("location") if isinstance(payload, dict) else None
    if not isinstance(loc, dict):
        raise WeatherDataError("Forecast has no location.")
    lat, lon = _num(loc.get("lat")), _num(loc.get("lon"))
    if lat is None or lon is None:
        raise WeatherDataError("Forecast location has no coordinates.")
    if abs(lat - requested[0]) > GRID_TOLERANCE_DEG or abs(lon - requested[1]) > GRID_TOLERANCE_DEG:
        raise WeatherDataError("Forecast location does not match the requested location.")
    days = (payload.get("forecast") or {}).get("forecastday")
    if not isinstance(days, list) or not days:
        raise WeatherDataError("Forecast has no forecast days.")
    hours = [h for d in days if isinstance(d, dict) for h in (d.get("hour") or [])]
    hours = [h for h in hours if isinstance(h, dict)]
    epochs = [h.get("time_epoch") for h in hours]
    if not epochs or not all(isinstance(t, int) and not isinstance(t, bool) for t in epochs):
        raise WeatherDataError("Forecast timestamps are invalid.")
    by_epoch = {t: h for t, h in zip(epochs, hours, strict=True)}

    def field(h, name) -> float | None:
        return _num(h.get(name)) if h is not None else None

    lo, hi = int(start.timestamp()), int(end.timestamp())
    times, wind, gust, rain, snow = [], [], [], [], []
    for t in sorted(by_epoch):
        if t < lo or t > hi:
            continue
        h, prev = by_epoch[t], by_epoch.get(t - HOUR)
        times.append(datetime.fromtimestamp(t, UTC))
        wind.append(field(h, "wind_mph"))
        gust.append(field(h, "gust_mph"))
        # Record T covers (T-1h, T]: the larger of the provider's T-1h and T amounts.
        for out, name in ((rain, "precip_mm"), (snow, "snow_cm")):
            a, b = field(prev, name), field(h, name)
            out.append(max(a, b) if a is not None and b is not None else None)
    if not times:
        raise WeatherDataError("Forecast does not cover the requested hours.")
    mph = {"mp/h": 1.0}
    return HourlySeries(
        times=tuple(times),
        wind_mph=tuple(convert(wind, "mp/h", mph, "wind")),
        rain_in=tuple(convert(rain, "mm", LIQUID_TO_INCH, "precipitation")),
        snow_in=tuple(convert(snow, "cm", SNOW_TO_INCH, "snowfall")),
        gust_mph=tuple(convert(gust, "mp/h", mph, "gusts")),
        grid_lat=lat,
        grid_lon=lon,
    )
