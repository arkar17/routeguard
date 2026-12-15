"""Corridor sampling: coverage, deduplication, adaptive resolution and validation."""

import math

import pytest

from routing.domain import corridor
from routing.domain.corridor import CorridorError, build_corridor
from routing.domain.geo import haversine_m
from routing.domain.models import LatLon


def line(a, b, n=200):
    return [
        LatLon(a[0] + (b[0] - a[0]) * i / (n - 1), a[1] + (b[1] - a[1]) * i / (n - 1))
        for i in range(n)
    ]


CHI, NASH = (41.85, -87.65), (36.17, -86.78)


def nearest_center_km(cells, p):
    return min(haversine_m(c.center, p) for c in cells) / 1000


def test_single_route_is_fully_covered_by_a_narrow_corridor():
    route = line(CHI, NASH)
    c = build_corridor([route])
    assert c.cell_km == corridor.BASE_CELL_KM and 0 < len(c.cells) <= corridor.TARGET_CELLS
    # Every route point lies inside the corridor (within half a cell diagonal of a centre).
    assert max(nearest_center_km(c.cells, p) for p in route) <= c.cell_km * math.sqrt(2) / 2 + 0.5
    # Far fewer cells than the route's bounding box would need.
    lat_span = abs(CHI[0] - NASH[0]) * 111.32
    assert len(c.cells) < 0.5 * (lat_span / c.cell_km) * (300 / c.cell_km)


def test_cells_are_roughly_square_in_km_despite_latitude():
    c = build_corridor([line(CHI, NASH)])
    for cell in c.cells[:: max(1, len(c.cells) // 10)]:
        (w, s), (e, _), _, (_, n), _ = cell.ring
        width = haversine_m(LatLon((s + n) / 2, w), LatLon((s + n) / 2, e)) / 1000
        height = haversine_m(LatLon(s, w), LatLon(n, w)) / 1000
        assert width == pytest.approx(c.cell_km, rel=0.02) and height == pytest.approx(
            c.cell_km, rel=0.01
        )


def test_three_overlapping_routes_are_deduplicated_and_cover_each_route():
    routes = [
        line(CHI, (39, -89.2)) + line((39, -89.2), NASH),
        line(CHI, NASH),
        line(CHI, (39.4, -85)) + line((39.4, -85), NASH),
    ]
    c = build_corridor(routes)
    ids = [cell.id for cell in c.cells]
    assert len(ids) == len(set(ids))
    singles = sum(len(build_corridor([r]).cells) for r in routes)
    assert len(c.cells) < singles  # shared start/end areas counted once
    for r in routes:
        assert max(nearest_center_km(c.cells, p) for p in r) <= c.cell_km * math.sqrt(2) / 2 + 0.5


def test_cell_ids_are_stable_and_order_independent():
    a, b = line(CHI, NASH), line(CHI, (39.4, -85))
    first = [x.id for x in build_corridor([a, b]).cells]
    assert first == [x.id for x in build_corridor([b, a]).cells]
    assert first == [x.id for x in build_corridor([a, b]).cells]


def test_repeated_points_and_very_short_route():
    p = LatLon(41.85, -87.65)
    c = build_corridor([[p, p, p, LatLon(41.86, -87.64)]])
    assert 1 <= len(c.cells) <= 9


def test_long_route_grows_cells_but_keeps_full_coverage_within_budget():
    coast = line((34.05, -118.24), (40.71, -74.0), 2000)  # ~3,900 km
    c = build_corridor([coast])
    assert c.cell_km > corridor.BASE_CELL_KM
    assert len(c.cells) <= corridor.TARGET_CELLS
    assert (
        max(nearest_center_km(c.cells, p) for p in coast[::20]) <= c.cell_km * math.sqrt(2) / 2 + 1
    )


@pytest.mark.parametrize(
    "routes",
    [
        [],
        [[LatLon(1, 1)]],
        [[LatLon(0, 0), LatLon(1, 1)]] * 4,
        [[LatLon(80, 0), LatLon(80.5, 1)]],  # polar
        [[LatLon(50, 179.9), LatLon(50, -179.9)]],  # antimeridian
        [[LatLon(float("nan"), 0), LatLon(1, 1)]],
        [line((30, -120), (45, -60), 50)],  # > 5,000 km extent
    ],
)
def test_unsupported_geometry_is_rejected(routes):
    with pytest.raises(CorridorError):
        build_corridor(routes)


def test_budget_failure_is_explicit_not_truncated(monkeypatch):
    monkeypatch.setattr(corridor, "MAX_CELL_KM", 30.0)
    monkeypatch.setattr(corridor, "MAX_CELLS", 50)
    with pytest.raises(CorridorError):
        build_corridor([line((34.05, -118.24), (40.71, -74.0), 500)])
