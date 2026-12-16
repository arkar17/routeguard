"""Weather analysis for planned routes: request planning, forecast matching, risk,
exposure aggregation, eligibility and recommendation (G3).

Forecast locations are deduplicated by exact checkpoint coordinates (rounded to 1e-6°,
about 0.1 m). Shared checkpoints, such as the common origin and destination of all
alternatives, are requested once and keep an explicit checkpoint -> location index.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from routing.domain.models import Checkpoint, NormalizedRoute, TimingSource
from routing.domain.recommendation import (
    Recommendation,
    RouteExposure,
    RouteFacts,
    aggregate_exposure,
    recommend,
)
from routing.domain.risk import CheckpointRisk, assess_checkpoint
from routing.domain.weather import ForecastMatch, match_forecast
from routing.services.openmeteo import OpenMeteoClient, WeatherBudgetExceeded

logger = logging.getLogger(__name__)

PROVIDER_ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"
PROVIDER_URL = "https://open-meteo.com/"


@dataclass(frozen=True)
class CheckpointWeather:
    match: ForecastMatch
    risk: CheckpointRisk


@dataclass(frozen=True)
class RouteWeather:
    checkpoints: list[CheckpointWeather]
    exposure: RouteExposure


@dataclass
class WeatherAnalysis:
    status: str  # complete | partial | unavailable
    routes: dict[str, RouteWeather]
    recommendation: Recommendation
    retrieved_at: datetime | None
    window: tuple[datetime, datetime] | None
    unique_locations: int
    checkpoint_count: int
    http_requests: int
    warnings: list[str] = field(default_factory=list)
    provider: str = PROVIDER_ATTRIBUTION
    provider_url: str | None = PROVIDER_URL


def _location_key(cp: Checkpoint) -> tuple[float, float]:
    return (round(cp.lat, 6), round(cp.lon, 6))


def analyse_weather(
    routes: Sequence[tuple[NormalizedRoute, list[Checkpoint]]],
    cargo_lb: float,
    overweight: bool,
    client: OpenMeteoClient,
) -> WeatherAnalysis:
    locations: list[tuple[float, float]] = []
    index_of: dict[tuple[float, float], int] = {}
    for _, cps in routes:
        for cp in cps:
            key = _location_key(cp)
            if key not in index_of:
                index_of[key] = len(locations)
                locations.append(key)
    etas = [cp.eta for _, cps in routes for cp in cps]

    warnings: list[str] = []
    try:
        fetched = client.fetch(locations, etas)
        series, retrieved_at = fetched.series, fetched.retrieved_at
        window = (fetched.window_start, fetched.window_end) if fetched.window_start else None
        requests = fetched.http_requests
        if fetched.failed_locations:
            warnings.append(
                f"Weather could not be retrieved for {fetched.failed_locations} of "
                f"{len(locations)} forecast locations. Affected checkpoints are Unknown, not Low."
            )
        if "weather_budget_exhausted" in fetched.errors:
            warnings.append(
                "This server's weather allowance is used up for now, so weather was not "
                "requested. Try again later, or explore the Demo scenario."
            )
        if "outside_forecast_horizon" in fetched.errors:
            warnings.append("The trip is beyond the available forecast horizon.")
    except WeatherBudgetExceeded as exc:
        series, retrieved_at, window, requests = [None] * len(locations), None, None, 0
        warnings.append(
            f"{exc} Weather was not analysed; choose a longer checkpoint interval or a shorter "
            "trip. The selected interval was not changed."
        )

    route_weather: dict[str, RouteWeather] = {}
    facts = []
    complete = incomplete = 0
    for route, cps in routes:
        items = []
        for cp in cps:
            m = match_forecast(series[index_of[_location_key(cp)]], cp.eta)
            items.append(CheckpointWeather(m, assess_checkpoint(m, cargo_lb)))
            if m.complete:
                complete += 1
            else:
                incomplete += 1
        exposure = aggregate_exposure(
            [i.risk for i in items], [cp.attributed_distance_m for cp in cps]
        )
        route_weather[route.route_id] = RouteWeather(items, exposure)
        facts.append(
            RouteFacts(
                route_id=route.route_id,
                name=f"Route {chr(ord('A') + len(facts))}",
                provider_index=route.provider_index,
                duration_s=route.travel_time_s,
                truck_compatibility=route.truck_compatibility.value,
                overweight=overweight,
                provider_timing=route.timing_source is TimingSource.PROVIDER_PROGRESS,
                exposure=exposure,
            )
        )
    if incomplete and complete:
        warnings.append(
            f"{incomplete} checkpoint(s) have incomplete forecasts (outside coverage or missing "
            "values). Their risk is Unknown."
        )
    status = "complete" if not incomplete else ("partial" if complete else "unavailable")
    return WeatherAnalysis(
        status=status,
        routes=route_weather,
        recommendation=recommend(facts),
        retrieved_at=retrieved_at,
        window=window,
        unique_locations=len(locations),
        checkpoint_count=complete + incomplete,
        http_requests=requests,
        warnings=warnings,
        provider=getattr(client, "attribution", PROVIDER_ATTRIBUTION),
        provider_url=getattr(client, "attribution_url", PROVIDER_URL),
    )
