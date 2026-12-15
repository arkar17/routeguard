"""Deterministic demonstration scenarios (G4).

Everything here is original synthetic data, generated in code. No provider response is
recorded or replayed. The scenario is fed through the *real* pipeline: route
normalisation, checkpoints and ETAs, forecast matching, risk classification, cargo
escalation, exposure aggregation, eligibility and ranking. Only the two provider clients
are replaced by synthetic stand-ins, and every response is labelled as simulated.

Route geometry is illustrative (smooth curves between two Midwest areas), not navigation
guidance.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from routing.domain.geo import cumulative_distances_m
from routing.domain.models import LatLon
from routing.domain.weather import HourlySeries
from routing.services.openmeteo import WeatherFetchResult, forecast_window
from routing.services.trip_planner import PlanRequest

DEMO_LABEL = "Simulated Data — Demonstration Only"
DEMO_TZ = "America/Chicago"
ORIGIN = LatLon(41.85, -87.65)
DESTINATION = LatLon(36.17, -86.78)
POINTS_PER_ROUTE = 400

# (bezier control point, average speed m/s). Provider order: A, B, C.
ROUTES = (
    (LatLon(39.2, -89.2), 25.0),  # A: western arc, slower
    (LatLon(39.01, -87.215), 27.5),  # B: direct, fastest
    (LatLon(39.4, -85.0), 26.0),  # C: eastern arc
)

# Synthetic weather in normalized units: (wind mph, rain in/h, snow in/h); None = missing.
Weather = tuple[float | None, float | None, float | None]
CALM: Weather = (12.0, 0.02, 0.0)


@dataclass(frozen=True)
class Zone:
    center: LatLon
    radius_deg: float
    weather: Weather


def _bezier(control: LatLon, t: float) -> LatLon:
    a, b = (1 - t) ** 2, 2 * t * (1 - t)
    c = t**2
    return LatLon(
        a * ORIGIN.lat + b * control.lat + c * DESTINATION.lat,
        a * ORIGIN.lon + b * control.lon + c * DESTINATION.lon,
    )


def _on_route(index: int, t: float) -> LatLon:
    return _bezier(ROUTES[index][0], t)


SCENARIOS: dict[str, dict] = {
    "mixed-risk": {
        "title": "Mixed weather risk with cargo escalation",
        "description": (
            "Route A has only Moderate weather. Route B is fastest but crosses High rain and "
            "Severe snowfall. Route C meets 48 mph sustained wind, which the > 30,000 lb cargo "
            "rule escalates from Severe to No Travel, and has a checkpoint with missing rainfall."
        ),
        "cargo_lb": 35_000,
        "zones": (
            Zone(_on_route(0, 0.5), 0.6, (29.0, 0.12, 0.0)),  # A: Moderate wind and rain
            Zone(_on_route(1, 0.38), 0.3, (16.0, 0.32, 0.0)),  # B: High rain
            Zone(_on_route(1, 0.62), 0.28, (18.0, 0.04, 2.3)),  # B: Severe snowfall
            Zone(_on_route(2, 0.45), 0.4, (48.0, 0.05, 0.0)),  # C: Severe wind -> No Travel
            Zone(_on_route(2, 0.8), 0.22, (14.0, None, 0.0)),  # C: rainfall missing
        ),
    },
    "no-eligible-route": {
        "title": "No eligible route",
        "description": (
            "A 56 mph sustained-wind band crosses every route. Wind of 55 mph or more is "
            "No Travel for any load, so no route can be recommended."
        ),
        "cargo_lb": 20_000,
        "zones": (Zone(LatLon(39.0, -87.2), 1.9, (56.0, 0.0, 0.0)),),
    },
}


def weather_at(zones: Sequence[Zone], lat: float, lon: float) -> Weather:
    """Weather of the first zone containing the point (degree-space circle), else calm."""
    for zone in zones:
        if (lat - zone.center.lat) ** 2 + (lon - zone.center.lon) ** 2 <= zone.radius_deg**2:
            return zone.weather
    return CALM


def _route_payload(index: int, departure: datetime) -> dict:
    control, speed = ROUTES[index]
    points = [_bezier(control, i / (POINTS_PER_ROUTE - 1)) for i in range(POINTS_PER_ROUTE)]
    cumulative = cumulative_distances_m(points)
    length = round(cumulative[-1])
    duration = round(length / speed)
    indices = sorted({*range(0, POINTS_PER_ROUTE, 10), POINTS_PER_ROUTE - 1})
    last = POINTS_PER_ROUTE - 1
    return {
        "summary": {
            "lengthInMeters": length,
            "travelTimeInSeconds": duration,
            "trafficDelayInSeconds": 0,
            "noTrafficTravelTimeInSeconds": duration,
            "departureTime": departure.isoformat(),
            "arrivalTime": (departure + timedelta(seconds=duration)).isoformat(),
        },
        "legs": [{"points": [{"latitude": p.lat, "longitude": p.lon} for p in points]}],
        "sections": [
            {
                "startPointIndex": 0,
                "endPointIndex": last,
                "sectionType": "TRAVEL_MODE",
                "travelMode": "truck",
            }
        ],
        "progress": [
            {
                "pointIndex": i,
                "distanceInMeters": length if i == last else round(cumulative[i]),
                "travelTimeInSeconds": duration if i == last else round(cumulative[i] / speed),
            }
            for i in indices
        ],
    }


class DemoRoutingClient:
    """Stands in for TomTomClient.calculate_route with synthetic, self-consistent routes."""

    def calculate_route(self, *, departure_at_utc: datetime, **_ignored) -> dict:
        return {"routes": [_route_payload(i, departure_at_utc) for i in range(len(ROUTES))]}


class DemoWeatherClient:
    """Stands in for OpenMeteoClient.fetch: hourly series over the same window, from zones."""

    def __init__(self, zones: Sequence[Zone], now: Callable[[], datetime]):
        self._zones, self._now = zones, now

    def fetch(self, locations, etas) -> WeatherFetchResult:
        start, end = forecast_window(etas, self._now())
        hours = int((end - start) / timedelta(hours=1)) + 1
        times = tuple(start + timedelta(hours=h) for h in range(hours))
        series = []
        for lat, lon in locations:
            wind, rain, snow = weather_at(self._zones, lat, lon)
            series.append(
                HourlySeries(
                    times=times,
                    wind_mph=(wind,) * hours,
                    rain_in=(rain,) * hours,  # per-hour accumulation, 1 h intervals
                    snow_in=(snow,) * hours,
                    gust_mph=(None if wind is None else wind * 1.4,) * hours,
                )
            )
        return WeatherFetchResult(series, start, end, self._now(), http_requests=0)


def demo_request(name: str, now: datetime) -> PlanRequest:
    tz = ZoneInfo(DEMO_TZ)
    day = now.astimezone(tz).date() + timedelta(days=1)
    departure = datetime.combine(day, time(8, 0), tzinfo=tz).astimezone(UTC)
    return PlanRequest(
        origin=ORIGIN,
        origin_label="Demo origin (Chicago area)",
        destination=DESTINATION,
        destination_label="Demo destination (Nashville area)",
        departure_at_utc=departure,
        departure_timezone=DEMO_TZ,
        load_weight_lb=SCENARIOS[name]["cargo_lb"],
        interval_miles=25,
    )
