"""Checkpoint generation, ETA interpolation and midpoint distance attribution.

All functions are pure. Distances are metres, times are seconds.

Algorithm (docs/decisions.md D-4):

1. Geodesic cumulative distance g[i] is computed along the road geometry.
2. It is reconciled onto TomTom's road distance using the progress anchors
   (pointIndex → distanceInMeters): between two anchors, a point's road distance is
   interpolated by its geodesic share of that stretch. The result r[i] matches the
   provider exactly at every anchor, including r[last] == lengthInMeters.
3. Checkpoint targets (0, every full interval, exact final length) are located on r,
   and their position is interpolated within the containing geometry segment. The
   origin and destination are the route's own first and last points.
4. Travel time at a target distance is interpolated linearly between the
   surrounding provider (distance, time) breakpoints.
"""

import bisect
import math
from collections.abc import Sequence
from datetime import datetime, timedelta

from routing.domain.geo import cumulative_distances_m
from routing.domain.models import Checkpoint, ExposureSegment, LatLon, TimingBreakpoint
from routing.domain.units import METERS_PER_MILE

SUPPORTED_INTERVALS_MILES = (10, 25, 50)

# Provider distances are whole metres and times whole seconds.
DISTANCE_TOLERANCE_M = 1.0
TIME_TOLERANCE_S = 1.0


class RouteGeometryError(ValueError):
    """Geometry cannot support checkpoints (too few points, zero length, non-finite)."""


class TimingDataError(ValueError):
    """Provider timing breakpoints are missing, inconsistent or out of range."""


def checkpoint_targets_m(length_m: float, interval_m: float) -> list[float]:
    """0, every complete interval, and the exact final length (never duplicated).

    An interior target within DISTANCE_TOLERANCE_M of the end merges into the final
    checkpoint, so a route that is an exact interval multiple ends cleanly.
    """
    if not math.isfinite(length_m) or length_m <= 0:
        raise RouteGeometryError("Route length must be a positive finite distance.")
    if not math.isfinite(interval_m) or interval_m <= 0:
        raise ValueError("Checkpoint interval must be positive.")
    targets = [0.0]
    k = 1
    while k * interval_m < length_m - DISTANCE_TOLERANCE_M:
        targets.append(k * interval_m)
        k += 1
    targets.append(length_m)
    return targets


def validate_breakpoints(
    breakpoints: Sequence[TimingBreakpoint],
    point_count: int,
    length_m: float,
    travel_time_s: float,
) -> tuple[TimingBreakpoint, ...]:
    """Check that breakpoints are usable anchors. Raises TimingDataError otherwise."""
    if len(breakpoints) < 2:
        raise TimingDataError("At least two timing breakpoints are required.")
    first, last = breakpoints[0], breakpoints[-1]
    if (first.point_index, first.distance_m, first.travel_time_s) != (0, 0, 0):
        raise TimingDataError("The first breakpoint must be the origin at zero distance and time.")
    if last.point_index != point_count - 1:
        raise TimingDataError("The last breakpoint must reference the final geometry point.")
    if abs(last.distance_m - length_m) > DISTANCE_TOLERANCE_M:
        raise TimingDataError("The last breakpoint distance does not match the route length.")
    if abs(last.travel_time_s - travel_time_s) > TIME_TOLERANCE_S:
        raise TimingDataError("The last breakpoint time does not match the route duration.")
    for prev, cur in zip(breakpoints, breakpoints[1:], strict=False):
        values = (cur.distance_m, cur.travel_time_s)
        if not all(math.isfinite(v) and v >= 0 for v in values):
            raise TimingDataError("Breakpoint values must be finite and non-negative.")
        if cur.point_index <= prev.point_index:
            raise TimingDataError("Breakpoint geometry indices must strictly increase.")
        if cur.distance_m < prev.distance_m:
            raise TimingDataError("Breakpoint distances must not decrease.")
        if cur.travel_time_s < prev.travel_time_s:
            raise TimingDataError("Breakpoint times must not decrease.")
    return tuple(breakpoints)


def interpolate_travel_time_s(breakpoints: Sequence[TimingBreakpoint], distance_m: float) -> float:
    """t = t1 + (d - d1) / (d2 - d1) * (t2 - t1) between the surrounding breakpoints.

    Where several breakpoints share one distance (the vehicle is stationary, e.g. a
    ferry wait), the latest time is used: the vehicle has left that position by then.
    This also means d2 > d1 whenever we divide, so there is no division by zero.
    """
    distances = [bp.distance_m for bp in breakpoints]
    if distance_m < distances[0] - DISTANCE_TOLERANCE_M:
        raise TimingDataError("Distance precedes the first breakpoint.")
    if distance_m > distances[-1] + DISTANCE_TOLERANCE_M:
        raise TimingDataError("Distance exceeds the last breakpoint.")
    i = bisect.bisect_right(distances, distance_m) - 1
    if i < 0:
        return breakpoints[0].travel_time_s
    if i >= len(breakpoints) - 1:
        return breakpoints[-1].travel_time_s
    lo, hi = breakpoints[i], breakpoints[i + 1]
    fraction = (distance_m - lo.distance_m) / (hi.distance_m - lo.distance_m)
    return lo.travel_time_s + fraction * (hi.travel_time_s - lo.travel_time_s)


def route_distance_per_point(
    points: Sequence[LatLon],
    length_m: float,
    anchors: Sequence[tuple[int, float]],
) -> list[float]:
    """Reconcile geodesic geometry distance onto provider road distance.

    ``anchors`` are (point_index, provider_distance_m), starting at (0, 0) and ending at
    (last_index, length_m). Between anchors, distance is spread by geodesic share. If a
    stretch has zero geodesic length (repeated points), it is spread evenly by index.
    """
    if len(points) < 2:
        raise RouteGeometryError("Route geometry needs at least two points.")
    for p in points:
        if not (math.isfinite(p.lat) and math.isfinite(p.lon)):
            raise RouteGeometryError("Route geometry contains non-finite coordinates.")
        if not (-90 <= p.lat <= 90 and -180 <= p.lon <= 180):
            raise RouteGeometryError("Route geometry contains out-of-range coordinates.")
    if anchors[0] != (0, 0) or anchors[-1][0] != len(points) - 1:
        raise RouteGeometryError("Distance anchors must span the whole geometry.")

    geodesic = cumulative_distances_m(points)
    road = [0.0] * len(points)
    for (ia, da), (ib, db) in zip(anchors, anchors[1:], strict=False):
        g_span = geodesic[ib] - geodesic[ia]
        for i in range(ia + 1, ib + 1):
            share = (geodesic[i] - geodesic[ia]) / g_span if g_span > 0 else (i - ia) / (ib - ia)
            road[i] = da + share * (db - da)
    road[-1] = length_m
    return road


def attribute_midpoint_distances(distances_m: Sequence[float]) -> list[float]:
    """Each checkpoint covers the road between its midpoints with its neighbours.

    The first checkpoint starts at the route start and the last ends at the route end,
    so the attributions are non-negative, contiguous and sum to the route length.
    """
    if len(distances_m) < 2:
        raise ValueError("At least two checkpoints are required.")
    for prev, cur in zip(distances_m, distances_m[1:], strict=False):
        if cur < prev:
            raise ValueError("Checkpoint distances must not decrease.")
    bounds = [distances_m[0]]
    bounds += [(a + b) / 2 for a, b in zip(distances_m, distances_m[1:], strict=False)]
    bounds.append(distances_m[-1])
    return [hi - lo for lo, hi in zip(bounds, bounds[1:], strict=False)]


def _locate(points: Sequence[LatLon], road: Sequence[float], target_m: float) -> LatLon:
    if target_m <= 0:
        return points[0]
    if target_m >= road[-1]:
        return points[-1]
    j = bisect.bisect_left(road, target_m)  # road[j-1] < target <= road[j]
    a, b = points[j - 1], points[j]
    span = road[j] - road[j - 1]
    f = (target_m - road[j - 1]) / span if span > 0 else 0.0
    # Linear in lat/lon within one road segment (metres to a few km long).
    return LatLon(a.lat + f * (b.lat - a.lat), a.lon + f * (b.lon - a.lon))


def build_checkpoints(
    *,
    route_id: str,
    points: Sequence[LatLon],
    length_m: float,
    travel_time_s: float,
    departure_at_utc: datetime,
    interval_miles: int,
    breakpoints: Sequence[TimingBreakpoint] | None,
) -> list[Checkpoint]:
    """Generate checkpoints with ETAs and attributed distances for one route.

    With ``breakpoints`` (validated provider progress), timing and distance anchors
    come from the provider. Without them, the documented fallback assumes constant
    average speed. The caller must label that as approximate.
    """
    if interval_miles not in SUPPORTED_INTERVALS_MILES:
        raise ValueError(f"Checkpoint interval must be one of {SUPPORTED_INTERVALS_MILES}.")
    if departure_at_utc.tzinfo is None:
        raise ValueError("Departure must be timezone-aware.")
    if not math.isfinite(travel_time_s) or travel_time_s < 0:
        raise TimingDataError("Route duration must be finite and non-negative.")

    targets = checkpoint_targets_m(length_m, interval_miles * METERS_PER_MILE)
    if breakpoints:
        anchors = [(bp.point_index, bp.distance_m) for bp in breakpoints]
        anchors[-1] = (anchors[-1][0], length_m)
    else:
        anchors = [(0, 0.0), (len(points) - 1, length_m)]
    road = route_distance_per_point(points, length_m, anchors)
    attributed = attribute_midpoint_distances(targets)

    checkpoints = []
    last = len(targets) - 1
    bounds = [targets[0]] + [(a + b) / 2 for a, b in zip(targets, targets[1:], strict=False)]
    bounds.append(targets[-1])
    for seq, (target, share) in enumerate(zip(targets, attributed, strict=True)):
        if breakpoints:
            elapsed = interpolate_travel_time_s(breakpoints, target)
        else:
            elapsed = travel_time_s * (target / length_m)
        if seq == last:
            elapsed = travel_time_s  # destination: exactly the provider's route duration
        position = _locate(points, road, target)
        checkpoints.append(
            Checkpoint(
                checkpoint_id=f"{route_id}-cp{seq:03d}",
                route_id=route_id,
                sequence=seq,
                lat=position.lat,
                lon=position.lon,
                distance_m=target,
                travel_time_s=elapsed,
                eta=departure_at_utc + timedelta(seconds=elapsed),
                is_origin=seq == 0,
                is_destination=seq == last,
                attributed_distance_m=share,
                segment=ExposureSegment(
                    start_m=bounds[seq],
                    end_m=bounds[seq + 1],
                    first_vertex=bisect.bisect_right(road, bounds[seq]),
                    end_vertex=bisect.bisect_left(road, bounds[seq + 1]),
                    start=_locate(points, road, bounds[seq]),
                    end=_locate(points, road, bounds[seq + 1]),
                ),
            )
        )
    return checkpoints
