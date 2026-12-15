"""TomTom JSON → domain types. Raw provider payloads never leave this module.

Every field is validated before use. A route that cannot be trusted is either rejected
(bad geometry or summary) or kept with clearly labelled approximate timing (bad or
missing progress breakpoints).
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from routing.domain.checkpoints import (
    TIME_TOLERANCE_S,
    RouteGeometryError,
    TimingDataError,
    route_distance_per_point,
    validate_breakpoints,
)
from routing.domain.models import (
    LatLon,
    NormalizedRoute,
    TimingBreakpoint,
    TimingSource,
    TruckCompatibility,
    UnsupportedSection,
)

MAX_GEOMETRY_POINTS = 50_000  # Chicago–Nashville is ~7,000; coast to coast stays well below
MAX_ROUTE_LENGTH_M = 6_000_000  # ~3,700 mi: longer than any contiguous-US truck trip

GEOCODE_ACCEPTED_TYPES = {"Geography", "Street", "Point Address", "Address Range", "Cross Street"}


class InvalidProviderResponse(ValueError):
    """The provider payload is malformed or inconsistent."""


def _num(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise InvalidProviderResponse(f"Field '{name}' is missing or not a finite number.")
    return float(value)


def _parse_time(value: Any, name: str) -> datetime:
    if not isinstance(value, str):
        raise InvalidProviderResponse(f"Field '{name}' is missing.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidProviderResponse(f"Field '{name}' is not an RFC 3339 time.") from exc
    if parsed.tzinfo is None:
        raise InvalidProviderResponse(f"Field '{name}' has no UTC offset.")
    return parsed.astimezone(UTC)


def _points(route: dict[str, Any]) -> list[LatLon]:
    legs = route.get("legs")
    if not isinstance(legs, list) or not legs:
        raise InvalidProviderResponse("Route has no legs.")
    points: list[LatLon] = []
    # Legs are concatenated as-is so indices match TomTom's route-level pointIndex.
    for leg in legs:
        raw = leg.get("points") if isinstance(leg, dict) else None
        if not isinstance(raw, list):
            raise InvalidProviderResponse("Route leg has no points.")
        for p in raw:
            if not isinstance(p, dict):
                raise InvalidProviderResponse("Route point is malformed.")
            # TomTom uses {latitude, longitude}; GeoJSON output swaps to [lon, lat] later.
            points.append(
                LatLon(_num(p.get("latitude"), "latitude"), _num(p.get("longitude"), "longitude"))
            )
    if len(points) < 2:
        raise InvalidProviderResponse("Route geometry has fewer than two points.")
    if len(points) > MAX_GEOMETRY_POINTS:
        raise InvalidProviderResponse("Route geometry exceeds the supported point count.")
    return points


def _breakpoints(route: dict[str, Any]) -> list[TimingBreakpoint] | None:
    raw = route.get("progress")
    if not isinstance(raw, list):
        return None
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("pointIndex"), int):
            raise TimingDataError("Progress entry is malformed.")
        try:
            out.append(
                TimingBreakpoint(
                    point_index=item["pointIndex"],
                    distance_m=_num(item.get("distanceInMeters"), "distanceInMeters"),
                    travel_time_s=_num(item.get("travelTimeInSeconds"), "travelTimeInSeconds"),
                )
            )
        except InvalidProviderResponse as exc:
            raise TimingDataError(str(exc)) from exc
    return out


@dataclass(frozen=True)
class _Compatibility:
    status: TruckCompatibility
    unsupported: tuple[UnsupportedSection, ...]


def _compatibility(route: dict[str, Any], road: list[float]) -> _Compatibility:
    sections = route.get("sections")
    travel = [
        s
        for s in (sections if isinstance(sections, list) else [])
        if isinstance(s, dict) and s.get("sectionType") == "TRAVEL_MODE"
    ]
    if not travel:
        return _Compatibility(TruckCompatibility.UNKNOWN, ())
    unsupported = []
    last = len(road) - 1
    for s in travel:
        mode = s.get("travelMode")
        if mode == "truck":
            continue
        start = s.get("startPointIndex")
        end = s.get("endPointIndex")
        if not (isinstance(start, int) and isinstance(end, int) and 0 <= start <= end <= last):
            start, end = 0, last  # unknown extent: assume the whole route is affected
        unsupported.append(
            UnsupportedSection(
                start_point_index=start,
                end_point_index=end,
                travel_mode=str(mode or "unknown"),
                start_distance_m=road[start],
                end_distance_m=road[end],
            )
        )
    status = (
        TruckCompatibility.INCOMPATIBLE_SECTIONS if unsupported else TruckCompatibility.COMPATIBLE
    )
    return _Compatibility(status, tuple(unsupported))


def normalize_route(route: Any, *, route_id: str, provider_index: int) -> NormalizedRoute:
    if not isinstance(route, dict):
        raise InvalidProviderResponse("Route is not an object.")
    summary = route.get("summary")
    if not isinstance(summary, dict):
        raise InvalidProviderResponse("Route summary is missing.")
    length_m = _num(summary.get("lengthInMeters"), "lengthInMeters")
    travel_time_s = _num(summary.get("travelTimeInSeconds"), "travelTimeInSeconds")
    if length_m <= 0 or length_m > MAX_ROUTE_LENGTH_M or travel_time_s < 0:
        raise InvalidProviderResponse("Route length or duration is out of range.")
    departure_at = _parse_time(summary.get("departureTime"), "departureTime")
    arrival_at = _parse_time(summary.get("arrivalTime"), "arrivalTime")
    points = _points(route)
    warnings: list[str] = []

    if abs((arrival_at - departure_at).total_seconds() - travel_time_s) > TIME_TOLERANCE_S:
        warnings.append("Provider arrival time differs from departure plus duration by over 1 s.")

    timing_source = TimingSource.PROVIDER_PROGRESS
    breakpoints: tuple[TimingBreakpoint, ...] = ()
    try:
        raw_bps = _breakpoints(route)
        if raw_bps is None:
            raise TimingDataError("Provider progress breakpoints are missing.")
        breakpoints = validate_breakpoints(raw_bps, len(points), length_m, travel_time_s)
    except TimingDataError as exc:
        timing_source = TimingSource.APPROXIMATE_AVERAGE_SPEED
        warnings.append(f"Checkpoint times are approximate (constant average speed): {exc}")

    anchors = (
        [(bp.point_index, bp.distance_m) for bp in breakpoints]
        if breakpoints
        else [(0, 0.0), (len(points) - 1, length_m)]
    )
    try:
        road = route_distance_per_point(points, length_m, anchors)
    except RouteGeometryError as exc:
        raise InvalidProviderResponse(str(exc)) from exc

    compat = _compatibility(route, road)
    if compat.status is TruckCompatibility.INCOMPATIBLE_SECTIONS:
        miles = sum(s.end_distance_m - s.start_distance_m for s in compat.unsupported) / 1609.344
        warnings.append(
            f"TomTom could not route {len(compat.unsupported)} section(s) (~{miles:.1f} mi) "
            "as a truck. This route is not fully truck-compatible."
        )
    elif compat.status is TruckCompatibility.UNKNOWN:
        warnings.append("TomTom returned no travel-mode sections; truck compatibility is unknown.")

    return NormalizedRoute(
        route_id=route_id,
        provider_index=provider_index,
        points=tuple(points),
        length_m=length_m,
        travel_time_s=travel_time_s,
        no_traffic_travel_time_s=_optional_num(summary.get("noTrafficTravelTimeInSeconds")),
        traffic_delay_s=_optional_num(summary.get("trafficDelayInSeconds")),
        departure_at=departure_at,
        arrival_at=arrival_at,
        breakpoints=breakpoints,
        timing_source=timing_source,
        truck_compatibility=compat.status,
        unsupported_sections=compat.unsupported,
        warnings=tuple(warnings),
    )


def _optional_num(value: Any) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _signature(route: NormalizedRoute) -> tuple:
    """Coarse geometry fingerprint (~11 m grid) used to drop duplicate alternatives."""
    step = max(1, len(route.points) // 200)
    sample = tuple((round(p.lat, 4), round(p.lon, 4)) for p in route.points[::step])
    return (round(route.length_m), sample)


def normalize_routes(payload: Any) -> tuple[list[NormalizedRoute], list[str]]:
    """Normalize all routes, preserving provider order. Returns (routes, warnings)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("routes"), list):
        raise InvalidProviderResponse("Response has no routes array.")
    routes: list[NormalizedRoute] = []
    warnings: list[str] = []
    seen: set[tuple] = set()
    for index, raw in enumerate(payload["routes"][:3]):
        try:
            route = normalize_route(raw, route_id=f"route-{len(routes) + 1}", provider_index=index)
        except InvalidProviderResponse:
            warnings.append(f"Provider route {index + 1} was malformed and has been omitted.")
            continue
        sig = _signature(route)
        if sig in seen:
            warnings.append(f"Provider route {index + 1} duplicated another route and was omitted.")
            continue
        seen.add(sig)
        routes.append(route)
    return routes, warnings


@dataclass(frozen=True)
class GeocodeResult:
    id: str | None
    label: str
    latitude: float
    longitude: float
    country_code: str | None
    country: str | None
    region: str | None
    municipality: str | None
    result_type: str
    confidence: float | None


def normalize_geocode(payload: Any) -> list[GeocodeResult]:
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise InvalidProviderResponse("Geocoding response has no results array.")
    out = []
    for r in payload["results"]:
        if not isinstance(r, dict) or r.get("type") not in GEOCODE_ACCEPTED_TYPES:
            continue
        pos, addr = r.get("position"), r.get("address")
        if not isinstance(pos, dict) or not isinstance(addr, dict):
            continue
        try:
            lat, lon = _num(pos.get("lat"), "lat"), _num(pos.get("lon"), "lon")
        except InvalidProviderResponse:
            continue
        label = addr.get("freeformAddress")
        if not isinstance(label, str) or not label.strip():
            continue
        confidence = r.get("matchConfidence")
        out.append(
            GeocodeResult(
                id=r.get("id") if isinstance(r.get("id"), str) else None,
                label=label.strip(),
                latitude=lat,
                longitude=lon,
                country_code=addr.get("countryCode"),
                country=addr.get("country"),
                region=addr.get("countrySubdivisionName") or addr.get("countrySubdivision"),
                municipality=addr.get("municipality"),
                result_type=str(r.get("entityType") or r.get("type")),
                confidence=_optional_num(confidence.get("score"))
                if isinstance(confidence, dict)
                else None,
            )
        )
    return out
