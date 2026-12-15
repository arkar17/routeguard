"""Geodesic helpers. Haversine on the IUGG mean Earth radius.

Haversine differs from the WGS84 ellipsoid by at most ~0.5 %. That error never reaches
the output directly: geometry distances are rescaled onto TomTom's reported road
distances between progress anchors (see checkpoints.route_distance_per_point).
"""

import math
from collections.abc import Sequence

from routing.domain.models import LatLon

EARTH_MEAN_RADIUS_M = 6_371_008.8


def haversine_m(a: LatLon, b: LatLon) -> float:
    phi1, phi2 = math.radians(a.lat), math.radians(b.lat)
    dphi = phi2 - phi1
    dlmb = math.radians(b.lon - a.lon)
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_MEAN_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def cumulative_distances_m(points: Sequence[LatLon]) -> list[float]:
    """Cumulative distance along the polyline. Repeated points add zero."""
    out = [0.0]
    for prev, cur in zip(points, points[1:], strict=False):
        out.append(out[-1] + haversine_m(prev, cur))
    return out
