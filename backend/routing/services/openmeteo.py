"""Open-Meteo Forecast API client (https://open-meteo.com/en/docs).

Requests native units (km/h, mm, cm) and converts them in routing.domain.weather using
the ``hourly_units`` metadata of each response. Locations are batched; each returned
object is mapped back by ``location_id`` and checked against the requested coordinate,
so a forecast can never be attributed to the wrong place. Nothing is persisted.

The free API is for non-commercial use; public-hosting suitability is unresolved
(docs/api-feasibility.md). Multi-location billing/quota accounting is undocumented, so
the per-trip budget below is deliberately conservative.
"""

import logging
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx

from routing.domain.weather import (
    LIQUID_TO_INCH,
    SNOW_TO_INCH,
    WIND_TO_MPH,
    HourlySeries,
    WeatherDataError,
    convert,
)
from routing.services.budget import openmeteo_budget, openmeteo_cooldown, upstream_slots
from routing.services.live import LIVE_DISABLED_CODE, live_enabled

logger = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARIABLES = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall")
BATCH_SIZE = 100  # locations per HTTP request (GET URL stays ~2.5 KB)
MAX_LOCATIONS_PER_TRIP = 1_200  # 3 coast-to-coast routes at 10 mi need ~900
MAX_CONCURRENCY = 1  # batches run one at a time, so a 429 stops the rest
TIMEOUT = httpx.Timeout(12.0, connect=4.0)
MAX_ATTEMPTS = 2
MAX_RETRY_AFTER_S = 2.0
DEFAULT_COOLDOWN_S = 60.0  # a 429 without Retry-After pauses Open-Meteo calls this long
MAX_COOLDOWN_S = 86_400.0  # the provider's longest window (daily limit)
FORECAST_HORIZON = timedelta(days=15)  # provider offers ~16 days; stay inside it
# Sanity bound only: the returned coordinate is the model grid cell (default best_match
# models: ~0.1-0.25 deg grids, and Open-Meteo may pick a neighbouring cell with a better
# elevation match). Correct mapping relies on request order + location_id, not on this.
GRID_TOLERANCE_DEG = 0.5


class WeatherBudgetExceeded(RuntimeError):
    pass


@dataclass
class WeatherFetchResult:
    series: list[HourlySeries | None]  # aligned with the requested locations
    window_start: datetime | None
    window_end: datetime | None
    retrieved_at: datetime
    http_requests: int = 0
    failed_locations: int = 0
    errors: list[str] = field(default_factory=list)


def floor_hour(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def ceil_hour(dt: datetime) -> datetime:
    f = floor_hour(dt)
    return f if f == dt.astimezone(UTC) else f + timedelta(hours=1)


def forecast_window(etas: Sequence[datetime], now: datetime) -> tuple[datetime, datetime] | None:
    """Smallest hourly window covering all ETAs: one leading hour for the precipitation
    interval start, the trailing hour for wind interpolation and the interval end.
    Clipped to the provider horizon; ETAs beyond it become unknown, never extrapolated.
    """
    start = floor_hour(min(etas)) - timedelta(hours=1)
    end = min(ceil_hour(max(etas)), floor_hour(now) + FORECAST_HORIZON)
    return (start, end) if start < end else None


class OpenMeteoClient:
    attribution = "Weather data by Open-Meteo.com (CC BY 4.0)"
    attribution_url = "https://open-meteo.com/"
    variable_count = len(HOURLY_VARIABLES)

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._client = httpx.Client(transport=transport, timeout=TIMEOUT)
        self._sleep = sleep
        self._now = now

    def fetch(
        self, locations: Sequence[tuple[float, float]], etas: Sequence[datetime]
    ) -> WeatherFetchResult:
        if len(locations) > MAX_LOCATIONS_PER_TRIP:
            raise WeatherBudgetExceeded(
                f"{len(locations)} forecast locations exceed the per-trip budget of "
                f"{MAX_LOCATIONS_PER_TRIP}."
            )
        now = self._now()
        result = WeatherFetchResult([None] * len(locations), None, None, now)
        window = forecast_window(etas, now) if etas else None
        if window is None:
            result.failed_locations = len(locations)
            result.errors.append("outside_forecast_horizon")
            return result
        result.window_start, result.window_end = window
        if not live_enabled():
            result.failed_locations = len(locations)
            result.errors.append(LIVE_DISABLED_CODE)
            return result
        # The provider already said it is rate limited: send nothing until its reset.
        if openmeteo_cooldown().blocked(now.timestamp()):
            logger.warning("open-meteo paused after a 429 (%d locations not sent)", len(locations))
            result.failed_locations = len(locations)
            result.errors.append("weather_rate_limited")
            return result
        # Reserve every location before the first call: refuse rather than half-fetch.
        if not openmeteo_budget().try_reserve(len(locations)):
            logger.warning("open-meteo budget exhausted (%d locations refused)", len(locations))
            result.failed_locations = len(locations)
            result.errors.append("weather_budget_exhausted")
            return result

        batches = [
            list(range(i, min(i + BATCH_SIZE, len(locations))))
            for i in range(0, len(locations), BATCH_SIZE)
        ]
        with ThreadPoolExecutor(max_workers=MAX_CONCURRENCY) as pool:
            outcomes = list(
                pool.map(lambda b: self._fetch_batch([locations[i] for i in b], window), batches)
            )
        for batch, (series_list, requests, error) in zip(batches, outcomes, strict=True):
            result.http_requests += requests
            if error:
                result.errors.append(error)
            for index, series in zip(batch, series_list, strict=True):
                result.series[index] = series
                if series is None:
                    result.failed_locations += 1
        return result

    # -- one batch ------------------------------------------------------------------------
    def _fetch_batch(self, points, window):
        params = {
            "latitude": ",".join(f"{lat:.6f}" for lat, _ in points),
            "longitude": ",".join(f"{lon:.6f}" for _, lon in points),
            "hourly": ",".join(HOURLY_VARIABLES),
            "timezone": "GMT",
            "timeformat": "unixtime",
            "start_hour": window[0].strftime("%Y-%m-%dT%H:%M"),
            "end_hour": window[1].strftime("%Y-%m-%dT%H:%M"),
        }
        requests = 0
        error = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            # A 429 seen by an earlier batch or request stops this one before sending.
            if openmeteo_cooldown().blocked(self._now().timestamp()):
                error = "weather_rate_limited"
                break
            # The first attempt was reserved by fetch(); a retry spends budget again.
            if attempt > 1 and not openmeteo_budget().try_reserve(len(points)):
                error = "weather_budget_exhausted"
                break
            requests += 1
            try:
                with upstream_slots("openmeteo").slot():
                    response = self._client.get(FORECAST_URL, params=params)
            except TimeoutError:
                error = "weather_unavailable"  # server busy: no slot within the wait
                break
            except httpx.TimeoutException:
                error = "weather_timeout"
                continue
            except httpx.HTTPError:
                error = "weather_unavailable"
                continue
            logger.info(
                "open-meteo batch of %d -> %d (attempt %d)",
                len(points),
                response.status_code,
                attempt,
            )
            if response.status_code != 200:
                # Open-Meteo names the limit hit (minutely, hourly or daily) in "reason".
                # Its free API takes no key, so the body holds nothing secret.
                logger.warning("open-meteo refused: %s", _reason(response))
            if response.status_code == 200:
                try:
                    return _normalize_batch(response.json(), points), requests, None
                except (ValueError, WeatherDataError):
                    return [None] * len(points), requests, "weather_invalid_response"
            if response.status_code == 429:
                error = "weather_rate_limited"
                retry_after = _retry_after(response)
                if (
                    attempt < MAX_ATTEMPTS
                    and retry_after is not None
                    and retry_after <= MAX_RETRY_AFTER_S
                ):
                    self._sleep(retry_after)
                    continue
                pause = DEFAULT_COOLDOWN_S if retry_after is None else retry_after
                openmeteo_cooldown().block_until(
                    self._now().timestamp() + min(max(pause, 1.0), MAX_COOLDOWN_S)
                )
                break
            if response.status_code >= 500:
                error = "weather_unavailable"
                if attempt < MAX_ATTEMPTS:
                    self._sleep(0.5)
                continue
            error = "weather_rejected_request"  # 4xx: permanent, not retried
            break
        return [None] * len(points), requests, error


def _reason(response: httpx.Response) -> str:
    try:
        return str(response.json().get("reason", ""))[:200]
    except (ValueError, AttributeError):
        return response.text[:200]


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(0.0, float(response.headers["Retry-After"]))
    except (KeyError, ValueError):
        return None


def _normalize_batch(payload, points) -> list[HourlySeries | None]:
    objects = [payload] if isinstance(payload, dict) else payload
    if not isinstance(objects, list) or len(objects) != len(points):
        raise WeatherDataError("Forecast response does not contain one entry per location.")
    out: list[HourlySeries | None] = [None] * len(points)
    for position, obj in enumerate(objects):
        if not isinstance(obj, dict):
            continue
        # Objects come back in request order; the first carries no location_id and later
        # ones state their request index. Both must agree, otherwise the object is rejected
        # (that location becomes Unknown) rather than re-mapped: the grid-distance check
        # alone cannot tell apart checkpoints that are closer than a model grid cell.
        index = obj.get("location_id", 0 if position == 0 else None)
        if index != position or isinstance(index, bool):
            logger.warning("open-meteo location %d: order/location_id mismatch", position)
            continue
        try:
            out[index] = _normalize_location(obj, points[index])
        except WeatherDataError as exc:
            logger.warning("open-meteo location %d rejected: %s", index, exc)
    return out


def _normalize_location(obj: dict, requested: tuple[float, float]) -> HourlySeries:
    lat, lon = obj.get("latitude"), obj.get("longitude")
    if not isinstance(lat, int | float) or not isinstance(lon, int | float):
        raise WeatherDataError("Forecast location has no coordinates.")
    if abs(lat - requested[0]) > GRID_TOLERANCE_DEG or abs(lon - requested[1]) > GRID_TOLERANCE_DEG:
        raise WeatherDataError("Forecast grid cell does not match the requested location.")
    hourly, units = obj.get("hourly"), obj.get("hourly_units")
    if not isinstance(hourly, dict) or not isinstance(units, dict):
        raise WeatherDataError("Forecast has no hourly block.")
    if units.get("time") != "unixtime":
        raise WeatherDataError("Forecast timestamps are not unixtime.")
    raw_times = hourly.get("time")
    if not isinstance(raw_times, list) or not raw_times:
        raise WeatherDataError("Forecast has no timestamps.")
    if not all(isinstance(t, int) and not isinstance(t, bool) for t in raw_times):
        raise WeatherDataError("Forecast timestamps are invalid.")
    for name in HOURLY_VARIABLES:
        if not isinstance(hourly.get(name), list) or name not in units:
            raise WeatherDataError(f"Forecast is missing '{name}'.")
    times = tuple(datetime.fromtimestamp(t, UTC) for t in raw_times)
    rain = convert(hourly["rain"], units["rain"], LIQUID_TO_INCH, "rain")
    showers = convert(hourly["showers"], units["showers"], LIQUID_TO_INCH, "showers")
    return HourlySeries(
        times=times,
        wind_mph=tuple(
            convert(hourly["wind_speed_10m"], units["wind_speed_10m"], WIND_TO_MPH, "wind")
        ),
        # Liquid rainfall = large-scale rain + convective showers; unknown if either is unknown.
        rain_in=tuple(
            r + s if r is not None and s is not None else None
            for r, s in zip(rain, showers, strict=True)
        ),
        snow_in=tuple(convert(hourly["snowfall"], units["snowfall"], SNOW_TO_INCH, "snowfall")),
        gust_mph=tuple(
            convert(hourly["wind_gusts_10m"], units["wind_gusts_10m"], WIND_TO_MPH, "gusts")
        ),
        grid_lat=float(lat),
        grid_lon=float(lon),
    )
