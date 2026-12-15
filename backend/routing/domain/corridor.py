"""Corridor sampling for the weather heatmap (pure, G5).

Grid: rows are latitude bands of ``cell_km``; within a row the longitude step is
``cell_km / (111.32 km * cos(row latitude))``, so cells are close to square in kilometres
at any latitude. Cell IDs ``r{row}c{col}`` are global (anchored at 0°, 0°), hence
stable for the same resolution regardless of which routes are sampled.

Retention: a cell is kept when its centre lies within ``half_width_km`` (1.5 cells: 37.5
km at the base resolution) of any route segment. Distances use a local equirectangular
projection centred on the cell, which is accurate to well under 1 % at these scales
(tens of km). Because ``half_width_km >= cell_km``, every route point is at most
``cell_km * sqrt(2) / 2`` from a retained cell centre, so no part of any route is left
uncovered.

Adaptive resolution: start at ``BASE_CELL_KM`` and grow the cell size by 25 % until the
retained cell count fits ``TARGET_CELLS``; fail explicitly if even ``MAX_CELL_KM`` exceeds
``MAX_CELLS``. Route sections are never dropped to meet a budget.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from routing.domain.geo import haversine_m
from routing.domain.models import LatLon

KM_PER_DEG_LAT = 111.32
BASE_CELL_KM = 25.0
MAX_CELL_KM = 120.0
GROWTH = 1.25
HALF_WIDTH_CELLS = 1.5  # corridor half-width in cells (>= 1 guarantees full route coverage)
TARGET_CELLS = 300
MAX_CELLS = 600
MAX_ROUTES = 3
MAX_POINTS_PER_ROUTE = 5_000
MAX_ABS_LAT = 75.0
MAX_EXTENT_KM = 5_000.0  # bounding-box diagonal


class CorridorError(ValueError):
    """Geometry the corridor sampler does not support (explicit, never silently fixed)."""


@dataclass(frozen=True)
class Cell:
    id: str
    row: int
    col: int
    center: LatLon
    # Closed ring (lon, lat): SW, SE, NE, NW, SW.
    ring: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Corridor:
    cells: tuple[Cell, ...]
    cell_km: float
    half_width_km: float


def _validate(routes: Sequence[Sequence[LatLon]]) -> None:
    if not routes or len(routes) > MAX_ROUTES:
        raise CorridorError(f"Provide between 1 and {MAX_ROUTES} routes.")
    for route in routes:
        if len(route) < 2 or len(route) > MAX_POINTS_PER_ROUTE:
            raise CorridorError(f"Each route needs 2 to {MAX_POINTS_PER_ROUTE} points.")
        for a, b in zip(route, route[1:], strict=False):
            if abs(b.lon - a.lon) > 180:
                raise CorridorError("Routes crossing the antimeridian are not supported.")
        for p in route:
            if not (math.isfinite(p.lat) and math.isfinite(p.lon)):
                raise CorridorError("Coordinates must be finite.")
            if abs(p.lat) > MAX_ABS_LAT or abs(p.lon) > 180:
                raise CorridorError(f"Latitudes beyond ±{MAX_ABS_LAT:g}° are not supported.")
    lats = [p.lat for r in routes for p in r]
    lons = [p.lon for r in routes for p in r]
    diagonal = haversine_m(LatLon(min(lats), min(lons)), LatLon(max(lats), max(lons))) / 1000
    if diagonal > MAX_EXTENT_KM:
        raise CorridorError(f"Routes span more than {MAX_EXTENT_KM:,.0f} km.")


def _thin(route: Sequence[LatLon], spacing_km: float) -> list[LatLon]:
    """Drop points closer than ``spacing_km`` to the last kept one; keep both ends."""
    out = [route[0]]
    for p in route[1:-1]:
        if haversine_m(out[-1], p) / 1000 >= spacing_km:
            out.append(p)
    if route[-1] != out[-1]:
        out.append(route[-1])
    return out


def _segment_distance_km(c: LatLon, a: LatLon, b: LatLon) -> float:
    """Distance from c to segment ab in a local equirectangular projection centred on c."""
    kx = KM_PER_DEG_LAT * math.cos(math.radians(c.lat))
    ax, ay = (a.lon - c.lon) * kx, (a.lat - c.lat) * KM_PER_DEG_LAT
    bx, by = (b.lon - c.lon) * kx, (b.lat - c.lat) * KM_PER_DEG_LAT
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length2))
    return math.hypot(ax + t * dx, ay + t * dy)


def _row_geometry(row: int, cell_km: float) -> tuple[float, float, float]:
    """(south latitude, north latitude, longitude step) for a row."""
    dlat = cell_km / KM_PER_DEG_LAT
    south = row * dlat
    mid = south + dlat / 2
    dlon = cell_km / (KM_PER_DEG_LAT * math.cos(math.radians(mid)))
    return south, south + dlat, dlon


def _sample(routes: Sequence[Sequence[LatLon]], cell_km: float, half_width_km: float) -> list[Cell]:
    dlat = cell_km / KM_PER_DEG_LAT
    kept: dict[tuple[int, int], Cell] = {}
    for route in routes:
        pts = _thin(route, cell_km / 4)
        for a, b in zip(pts, pts[1:], strict=False):
            reach_lat = half_width_km / KM_PER_DEG_LAT
            lo_row = math.floor((min(a.lat, b.lat) - reach_lat) / dlat)
            hi_row = math.floor((max(a.lat, b.lat) + reach_lat) / dlat)
            for row in range(lo_row, hi_row + 1):
                south, north, dlon = _row_geometry(row, cell_km)
                reach_lon = reach_lat * dlon * KM_PER_DEG_LAT / cell_km
                lo_col = math.floor((min(a.lon, b.lon) - reach_lon) / dlon)
                hi_col = math.floor((max(a.lon, b.lon) + reach_lon) / dlon)
                for col in range(lo_col, hi_col + 1):
                    key = (row, col)
                    if key in kept:
                        continue
                    west = col * dlon
                    center = LatLon((south + north) / 2, west + dlon / 2)
                    if _segment_distance_km(center, a, b) <= half_width_km:
                        kept[key] = Cell(
                            id=f"r{row}c{col}",
                            row=row,
                            col=col,
                            center=center,
                            ring=(
                                (west, south),
                                (west + dlon, south),
                                (west + dlon, north),
                                (west, north),
                                (west, south),
                            ),
                        )
    return sorted(kept.values(), key=lambda c: (c.row, c.col))


def build_corridor(routes: Sequence[Sequence[LatLon]]) -> Corridor:
    _validate(routes)
    cell_km = BASE_CELL_KM
    while True:
        half_width_km = cell_km * HALF_WIDTH_CELLS
        cells = _sample(routes, cell_km, half_width_km)
        if len(cells) <= TARGET_CELLS:
            return Corridor(tuple(cells), cell_km, half_width_km)
        next_km = cell_km * GROWTH
        if next_km > MAX_CELL_KM:
            if len(cells) <= MAX_CELLS:
                return Corridor(tuple(cells), cell_km, half_width_km)
            raise CorridorError("The corridor is too large to sample within the cell budget.")
        cell_km = next_km
