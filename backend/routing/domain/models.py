"""Provider-independent domain types for routes and checkpoints."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class TruckCompatibility(StrEnum):
    COMPATIBLE = "compatible"  # every travel-mode section is `truck`
    INCOMPATIBLE_SECTIONS = "incompatible_sections"  # at least one section is not `truck`
    UNKNOWN = "unknown"  # provider returned no travel-mode information


class TimingSource(StrEnum):
    PROVIDER_PROGRESS = "provider_progress"  # TomTom cumulative distance/time breakpoints
    APPROXIMATE_AVERAGE_SPEED = "approximate_average_speed"  # labelled fallback


@dataclass(frozen=True)
class LatLon:
    lat: float
    lon: float


@dataclass(frozen=True)
class TimingBreakpoint:
    """Cumulative provider progress at a geometry index."""

    point_index: int
    distance_m: float
    travel_time_s: float


@dataclass(frozen=True)
class UnsupportedSection:
    start_point_index: int
    end_point_index: int
    travel_mode: str
    start_distance_m: float = 0.0
    end_distance_m: float = 0.0


@dataclass(frozen=True)
class NormalizedRoute:
    route_id: str
    provider_index: int
    points: tuple[LatLon, ...]
    length_m: float
    travel_time_s: float
    no_traffic_travel_time_s: float | None
    traffic_delay_s: float | None
    departure_at: datetime  # timezone-aware
    arrival_at: datetime  # timezone-aware
    breakpoints: tuple[TimingBreakpoint, ...]
    timing_source: TimingSource
    truck_compatibility: TruckCompatibility
    unsupported_sections: tuple[UnsupportedSection, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ExposureSegment:
    """The road stretch a checkpoint's attributed distance covers (midpoint to midpoint).

    The polyline is ``[start] + geometry[first_vertex:end_vertex] + [end]``: interior
    route vertices plus exactly interpolated boundary points, so it follows the road.
    """

    start_m: float
    end_m: float
    first_vertex: int
    end_vertex: int  # exclusive
    start: LatLon
    end: LatLon


@dataclass(frozen=True)
class Checkpoint:
    checkpoint_id: str
    route_id: str
    sequence: int
    lat: float
    lon: float
    distance_m: float
    travel_time_s: float
    eta: datetime  # UTC
    is_origin: bool
    is_destination: bool
    attributed_distance_m: float
    segment: ExposureSegment | None = None
