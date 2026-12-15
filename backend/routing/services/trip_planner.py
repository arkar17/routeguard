"""Trip planning orchestration: routing, checkpoints, ETAs (G2) and weather analysis (G3)."""

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from routing.domain.checkpoints import build_checkpoints
from routing.domain.models import Checkpoint, LatLon, NormalizedRoute, TimingSource
from routing.domain.units import REFERENCE_VEHICLE
from routing.services.normalize import InvalidProviderResponse, normalize_routes
from routing.services.openmeteo import OpenMeteoClient
from routing.services.timezones import timezone_for
from routing.services.tomtom import ProviderError, TomTomClient
from routing.services.weather_analysis import WeatherAnalysis, analyse_weather

logger = logging.getLogger(__name__)

REQUESTED_ROUTE_COUNT = 3


@dataclass(frozen=True)
class PlanRequest:
    origin: LatLon
    origin_label: str
    destination: LatLon
    destination_label: str
    departure_at_utc: datetime
    departure_timezone: str
    load_weight_lb: float
    interval_miles: int


@dataclass(frozen=True)
class PlannedRoute:
    route: NormalizedRoute
    checkpoints: list[Checkpoint]


@dataclass(frozen=True)
class TripPlan:
    trip_id: str
    request: PlanRequest
    destination_timezone: str | None
    vehicle_weight_lb: float
    vehicle_weight_kg: int
    overweight: bool
    routes: list[PlannedRoute]
    warnings: list[str] = field(default_factory=list)
    weather: WeatherAnalysis | None = None
    timings_ms: dict[str, float] = field(default_factory=dict)


def plan_trip(
    req: PlanRequest, client: TomTomClient, weather_client: OpenMeteoClient | None = None
) -> TripPlan:
    started = time.perf_counter()
    vehicle_kg = REFERENCE_VEHICLE.combined_weight_kg(req.load_weight_lb)
    overweight = REFERENCE_VEHICLE.exceeds_gross_limit(req.load_weight_lb)
    warnings: list[str] = []
    if overweight:
        warnings.append(
            f"Cargo of {req.load_weight_lb:,.0f} lb plus the assumed "
            f"{REFERENCE_VEHICLE.empty_weight_lb:,} lb empty truck exceeds the reference "
            f"{REFERENCE_VEHICLE.gross_weight_limit_lb:,} lb gross limit. Routes are shown "
            "for information only and are not operationally suitable for this vehicle."
        )

    payload = client.calculate_route(
        origin=(req.origin.lat, req.origin.lon),
        destination=(req.destination.lat, req.destination.lon),
        departure_at_utc=req.departure_at_utc,
        vehicle_weight_kg=vehicle_kg,
        axles=REFERENCE_VEHICLE.axles,
        max_alternatives=REQUESTED_ROUTE_COUNT - 1,
    )
    routed = time.perf_counter()
    try:
        routes, route_warnings = normalize_routes(payload)
    except InvalidProviderResponse as exc:
        raise ProviderError(
            "provider_invalid_response", "The routing provider returned invalid data."
        ) from exc
    warnings += route_warnings
    if not routes:
        raise ProviderError("no_route", "No usable truck route was returned for this trip.")
    if len(routes) < REQUESTED_ROUTE_COUNT:
        warnings.append(
            f"TomTom returned {len(routes)} distinct route(s) of the {REQUESTED_ROUTE_COUNT} "
            "requested. No alternatives were fabricated."
        )

    planned = []
    for route in routes:
        checkpoints = build_checkpoints(
            route_id=route.route_id,
            points=route.points,
            length_m=route.length_m,
            travel_time_s=route.travel_time_s,
            departure_at_utc=route.departure_at,
            interval_miles=req.interval_miles,
            breakpoints=route.breakpoints
            if route.timing_source is TimingSource.PROVIDER_PROGRESS
            else None,
        )
        planned.append(PlannedRoute(route=route, checkpoints=checkpoints))

    checkpointed = time.perf_counter()

    weather = None
    if weather_client is not None:
        # Weather failure never discards the valid routes: the analysis degrades to
        # partial/unavailable and no route becomes eligible without complete weather.
        weather = analyse_weather(
            [(p.route, p.checkpoints) for p in planned],
            req.load_weight_lb,
            overweight,
            weather_client,
        )
        warnings += weather.warnings
    finished = time.perf_counter()
    timings = {
        "routing": (routed - started) * 1000,
        "checkpoints": (checkpointed - routed) * 1000,
        "weather_and_risk": (finished - checkpointed) * 1000,
        "total": (finished - started) * 1000,
    }
    logger.info("trip planned: %s", {k: round(v) for k, v in timings.items()})

    return TripPlan(
        timings_ms=timings,
        weather=weather,
        trip_id=uuid.uuid4().hex,
        request=req,
        destination_timezone=timezone_for(req.destination.lat, req.destination.lon),
        vehicle_weight_lb=REFERENCE_VEHICLE.combined_weight_lb(req.load_weight_lb),
        vehicle_weight_kg=vehicle_kg,
        overweight=overweight,
        routes=planned,
        warnings=warnings,
    )
