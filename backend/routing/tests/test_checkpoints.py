from datetime import UTC, datetime, timedelta

import pytest

from routing.domain.checkpoints import (
    RouteGeometryError,
    TimingDataError,
    attribute_midpoint_distances,
    build_checkpoints,
    checkpoint_targets_m,
    interpolate_travel_time_s,
    route_distance_per_point,
    validate_breakpoints,
)
from routing.domain.geo import cumulative_distances_m
from routing.domain.models import LatLon, TimingBreakpoint
from routing.tests.synthetic import MILE, straight_points

DEPART = datetime(2026, 12, 16, 14, 0, tzinfo=UTC)


def miles(values):
    return [round(v / MILE, 6) for v in values]


# -- targets ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("length_mi", "interval", "expected"),
    [
        (115, 25, [0, 25, 50, 75, 100, 115]),  # final partial interval
        (100, 25, [0, 25, 50, 75, 100]),  # exact multiple: no duplicate final point
        (8, 25, [0, 8]),  # shorter than one interval
        (35, 10, [0, 10, 20, 30, 35]),
        (120, 50, [0, 50, 100, 120]),
    ],
)
def test_checkpoint_targets(length_mi, interval, expected):
    assert miles(checkpoint_targets_m(length_mi * MILE, interval * MILE)) == expected


def test_target_within_a_metre_of_the_end_merges_into_final():
    targets = checkpoint_targets_m(100 * MILE + 0.4, 25 * MILE)
    assert len(targets) == 5 and targets[-1] == 100 * MILE + 0.4


def test_zero_length_route_is_rejected():
    with pytest.raises(RouteGeometryError):
        checkpoint_targets_m(0, 25 * MILE)


# -- midpoint attribution -------------------------------------------------------------------
def test_midpoint_attribution_matches_specification():
    distances = [d * MILE for d in (0, 25, 50, 75, 100, 115)]
    attributed = attribute_midpoint_distances(distances)
    assert miles(attributed) == [12.5, 25, 25, 25, 20, 7.5]
    assert sum(attributed) == pytest.approx(115 * MILE, abs=1e-6)
    assert all(a >= 0 for a in attributed)


def test_two_checkpoint_route_splits_in_half():
    assert miles(attribute_midpoint_distances([0, 8 * MILE])) == [4, 4]


# -- ETA interpolation ---------------------------------------------------------------------
BPS = [
    TimingBreakpoint(0, 0, 0),
    TimingBreakpoint(3, 1000, 50),
    TimingBreakpoint(5, 1000, 110),  # stationary 60 s (e.g. a wait) at 1,000 m
    TimingBreakpoint(9, 3000, 190),
]


def test_eta_at_exact_breakpoint():
    assert interpolate_travel_time_s(BPS, 0) == 0
    assert interpolate_travel_time_s(BPS, 3000) == 190


def test_eta_interpolates_between_breakpoints():
    assert interpolate_travel_time_s(BPS, 500) == pytest.approx(25)
    assert interpolate_travel_time_s(BPS, 2000) == pytest.approx(150)


def test_duplicate_distance_uses_latest_time_without_division_by_zero():
    assert interpolate_travel_time_s(BPS, 1000) == 110


@pytest.mark.parametrize(
    "bad",
    [
        [TimingBreakpoint(0, 0, 0), TimingBreakpoint(9, 2000, 100), TimingBreakpoint(9, 3000, 190)],
        [TimingBreakpoint(0, 0, 0), TimingBreakpoint(4, 2000, 100), TimingBreakpoint(9, 1500, 190)],
        [TimingBreakpoint(0, 0, 0), TimingBreakpoint(4, 2000, 200), TimingBreakpoint(9, 3000, 190)],
        [TimingBreakpoint(1, 0, 0), TimingBreakpoint(9, 3000, 190)],
        [TimingBreakpoint(0, 0, 0), TimingBreakpoint(8, 3000, 190)],  # wrong final index
        [TimingBreakpoint(0, 0, 0), TimingBreakpoint(9, 2500, 190)],  # final != length
    ],
)
def test_invalid_breakpoints_are_rejected(bad):
    with pytest.raises(TimingDataError):
        validate_breakpoints(bad, point_count=10, length_m=3000, travel_time_s=190)


# -- geometry reconciliation and checkpoint placement --------------------------------------
def test_road_distance_is_pinned_to_provider_anchors_and_survives_repeated_points():
    pts = straight_points(6)
    pts.insert(3, pts[2])  # repeated point
    geodesic = cumulative_distances_m(pts)
    provider_length = geodesic[-1] * 1.02  # road 2 % longer than geometry
    road = route_distance_per_point(
        pts, provider_length, [(0, 0), (4, 2500.0), (6, provider_length)]
    )
    assert road[0] == 0 and road[4] == 2500.0 and road[-1] == provider_length
    assert road[3] == road[2]  # repeated point adds no distance
    assert all(b >= a for a, b in zip(road, road[1:], strict=False))


def test_invalid_geometry_is_rejected():
    with pytest.raises(RouteGeometryError):
        route_distance_per_point([LatLon(36, -87)], 10, [(0, 0), (0, 10)])
    with pytest.raises(RouteGeometryError):
        route_distance_per_point([LatLon(36, -87), LatLon(95, -87)], 10, [(0, 0), (1, 10)])


def _route(n=200, speed=25.0):
    pts = straight_points(n)  # ~1.11 km steps, ~137 mi total for n=200
    geodesic = cumulative_distances_m(pts)
    length = geodesic[-1]
    duration = length / speed
    bps = [TimingBreakpoint(i, geodesic[i], geodesic[i] / speed) for i in range(0, n - 1, 7)]
    bps.append(TimingBreakpoint(n - 1, length, duration))
    return pts, length, duration, bps


@pytest.mark.parametrize("interval", [10, 25, 50])
def test_build_checkpoints_for_each_interval(interval):
    pts, length, duration, bps = _route()
    cps = build_checkpoints(
        route_id="route-1",
        points=pts,
        length_m=length,
        travel_time_s=duration,
        departure_at_utc=DEPART,
        interval_miles=interval,
        breakpoints=bps,
    )
    interior = [c.distance_m for c in cps[1:-1]]
    assert all(d == pytest.approx(k * interval * MILE) for k, d in enumerate(interior, start=1))
    # origin and destination are the route's own endpoints
    assert (cps[0].lat, cps[0].lon) == (pts[0].lat, pts[0].lon) and cps[0].is_origin
    assert (cps[-1].lat, cps[-1].lon) == (pts[-1].lat, pts[-1].lon) and cps[-1].is_destination
    assert cps[0].eta == DEPART
    assert cps[-1].eta == DEPART + timedelta(seconds=duration)
    assert cps[-1].distance_m == length
    assert sum(c.attributed_distance_m for c in cps) == pytest.approx(length, abs=1e-6)
    assert [c.sequence for c in cps] == list(range(len(cps)))
    assert all(b.eta >= a.eta for a, b in zip(cps, cps[1:], strict=False))
    assert len({c.checkpoint_id for c in cps}) == len(cps)


def test_checkpoint_positions_follow_the_road_not_a_straight_origin_destination_line():
    # An L-shaped road: north 50 points, then east 50 points.
    north = straight_points(51)
    corner = north[-1]
    east = [LatLon(corner.lat, corner.lon + i * 0.01) for i in range(1, 51)]
    pts = north + east
    geodesic = cumulative_distances_m(pts)
    cps = build_checkpoints(
        route_id="r",
        points=pts,
        length_m=geodesic[-1],
        travel_time_s=geodesic[-1] / 25,
        departure_at_utc=DEPART,
        interval_miles=10,
        breakpoints=None,
    )
    first_leg = [c for c in cps if c.distance_m <= geodesic[50]]
    assert all(c.lon == pytest.approx(-87.0) for c in first_leg)  # still on the north leg


def test_eta_crossing_daylight_saving_end_is_exact_in_utc():
    # 00:30 CDT on 2026-11-01 = 05:30Z; a 4 h trip crosses the 02:00 fall-back.
    depart = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    pts, length, _, _ = _route()
    cps = build_checkpoints(
        route_id="r",
        points=pts,
        length_m=length,
        travel_time_s=4 * 3600,
        departure_at_utc=depart,
        interval_miles=50,
        breakpoints=None,
    )
    assert cps[-1].eta == datetime(2026, 11, 1, 9, 30, tzinfo=UTC)


def test_exposure_segments_are_contiguous_and_follow_the_road_geometry():
    from routing.domain.checkpoints import build_checkpoints as build
    from routing.domain.geo import cumulative_distances_m, haversine_m
    from routing.tests.synthetic import straight_points

    pts = straight_points(200)
    length = cumulative_distances_m(pts)[-1]
    cps = build(
        route_id="r",
        points=pts,
        length_m=length,
        travel_time_s=1000.0,
        departure_at_utc=datetime(2026, 12, 16, 14, tzinfo=UTC),
        interval_miles=25,
        breakpoints=None,
    )
    assert cps[0].segment.start == pts[0] and cps[-1].segment.end == pts[-1]
    for a, b in zip(cps, cps[1:], strict=False):
        assert a.segment.end_m == b.segment.start_m and a.segment.end == b.segment.start
    for c in cps:
        seg = c.segment
        assert seg.end_m - seg.start_m == pytest.approx(c.attributed_distance_m)
        line = [seg.start, *pts[seg.first_vertex : seg.end_vertex], seg.end]
        walked = sum(haversine_m(p, q) for p, q in zip(line, line[1:], strict=False))
        assert walked == pytest.approx(c.attributed_distance_m, rel=1e-6)
