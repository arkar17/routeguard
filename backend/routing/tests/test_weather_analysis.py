"""Checkpoint -> forecast-location mapping across routes (shared endpoints deduplicated)."""

from datetime import UTC, datetime, timedelta

import httpx

from routing.domain.models import Checkpoint
from routing.services.openmeteo import OpenMeteoClient
from routing.services.weather_analysis import analyse_weather
from routing.tests.synthetic import openmeteo_handler

T = datetime(2026, 12, 16, 14, tzinfo=UTC)


class FakeRoute:
    def __init__(self, rid, idx):
        from routing.domain.models import TimingSource, TruckCompatibility

        self.route_id, self.provider_index, self.travel_time_s = rid, idx, 7200.0
        self.truck_compatibility = TruckCompatibility.COMPATIBLE
        self.timing_source = TimingSource.PROVIDER_PROGRESS


def cps(rid, middle):
    pts = [(41.0, -87.0), middle, (36.0, -86.0)]
    return [
        Checkpoint(
            checkpoint_id=f"{rid}-cp{i:03d}",
            route_id=rid,
            sequence=i,
            lat=lat,
            lon=lon,
            distance_m=i * 1000.0,
            travel_time_s=i * 3600.0,
            eta=T + timedelta(hours=i),
            is_origin=i == 0,
            is_destination=i == 2,
            attributed_distance_m=[500.0, 1000.0, 500.0][i],
        )
        for i, (lat, lon) in enumerate(pts)
    ]


def test_shared_points_are_requested_once_and_mapped_back():
    calls = []
    wx = lambda lat, lon, t: (lat * 1.609344, 0, 0, 0)  # noqa: E731 - wind mph == latitude
    client = OpenMeteoClient(
        transport=httpx.MockTransport(openmeteo_handler(wx, calls=calls)),
        now=lambda: datetime(2026, 12, 15, tzinfo=UTC),
    )
    routes = [
        (FakeRoute("route-1", 0), cps("route-1", (39.0, -86.5))),
        (FakeRoute("route-2", 1), cps("route-2", (38.0, -87.5))),
    ]
    result = analyse_weather(routes, 0, False, client)
    assert result.unique_locations == 4 and result.checkpoint_count == 6 and len(calls) == 1
    for rid, mid_lat in (("route-1", 39.0), ("route-2", 38.0)):
        winds = [c.match.wind_mph for c in result.routes[rid].checkpoints]
        assert winds[0] == 41.0 and winds[1] == mid_lat and winds[2] == 36.0
    # Origin interval starts one hour before the earliest ETA, so everything is complete.
    assert result.status == "complete" and result.recommendation.route_id == "route-1"
