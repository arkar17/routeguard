"""TomTom client and normalization, against synthetic payloads via httpx.MockTransport."""

import logging
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from routing.domain.models import TimingSource, TruckCompatibility
from routing.domain.units import REFERENCE_VEHICLE
from routing.services.normalize import normalize_routes
from routing.services.tomtom import NoRouteFoundError, ProviderError, TomTomClient
from routing.tests.synthetic import (
    route_payload,
    routes_response,
    straight_points,
    three_distinct_routes,
)

KEY = "unit-test-key-0123456789"


def client_for(handler, calls=None):
    def wrapped(request):
        if calls is not None:
            calls.append(request)
        return handler(request)

    return TomTomClient(api_key=KEY, transport=httpx.MockTransport(wrapped), sleep=lambda s: None)


def route(client, cargo_lb=20_000):
    return client.calculate_route(
        origin=(41.883229, -87.632398),
        destination=(36.1663493, -86.7790541),
        departure_at_utc=datetime(2026, 12, 16, 14, 0, tzinfo=UTC),
        vehicle_weight_kg=REFERENCE_VEHICLE.combined_weight_kg(cargo_lb),
        axles=REFERENCE_VEHICLE.axles,
    )


# -- request construction ------------------------------------------------------------------
def test_truck_route_request_parameters():
    calls = []
    route(client_for(lambda r: httpx.Response(200, json=three_distinct_routes()), calls))
    url = urlsplit(str(calls[0].url))
    q = parse_qs(url.query)
    assert url.path == "/routing/1/calculateRoute/41.883229,-87.632398:36.166349,-86.779054/json"
    assert q["travelMode"] == ["truck"]
    assert q["vehicleCommercial"] == ["true"]
    assert q["vehicleWeight"] == ["24948"]  # (35,000 + 20,000) lb × 0.45359237
    assert q["vehicleNumberOfAxles"] == ["5"]
    assert q["maxAlternatives"] == ["2"]
    assert q["departAt"] == ["2026-12-16T14:00:00Z"]
    assert q["extendedRouteRepresentation"] == ["distance", "travelTime"]
    assert q["sectionType"] == ["travelMode"]
    assert "trailerCount" not in q and "vehicleTrailerCount" not in q


def test_geocode_query_is_url_encoded():
    calls = []
    client = client_for(lambda r: httpx.Response(200, json={"results": []}), calls)
    client.geocode("St. Louis, MO & co/x", limit=5)
    assert calls[0].url.raw_path.startswith(
        b"/search/2/geocode/St.%20Louis%2C%20MO%20%26%20co%2Fx.json"
    )


# -- resilience ----------------------------------------------------------------------------
def test_auth_failure_is_not_retried():
    calls = []
    client = client_for(lambda r: httpx.Response(403, json={"detailedError": {"code": "x"}}), calls)
    with pytest.raises(ProviderError) as exc:
        route(client)
    assert exc.value.code == "provider_auth_failed" and len(calls) == 1


def test_server_error_is_retried_once_then_succeeds():
    responses = iter([httpx.Response(503), httpx.Response(200, json=three_distinct_routes())])
    calls = []
    payload = route(client_for(lambda r: next(responses), calls))
    assert len(calls) == 2 and len(payload["routes"]) == 3


def test_rate_limit_respects_short_retry_after_then_surfaces():
    calls = []
    client = client_for(lambda r: httpx.Response(429, headers={"Retry-After": "1"}), calls)
    with pytest.raises(ProviderError) as exc:
        route(client)
    assert exc.value.code == "provider_rate_limited"
    assert exc.value.retry_after_s == 1 and len(calls) == 2


def test_timeout_maps_to_provider_timeout():
    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderError) as exc:
        route(client_for(boom))
    assert exc.value.code == "provider_timeout"


def test_malformed_json_and_no_route():
    with pytest.raises(ProviderError) as exc:
        route(client_for(lambda r: httpx.Response(200, content=b"<html>")))
    assert exc.value.code == "provider_invalid_response"
    no_route = {"detailedError": {"code": "NO_ROUTE_FOUND", "message": "No valid route found"}}
    with pytest.raises(NoRouteFoundError):
        route(client_for(lambda r: httpx.Response(400, json=no_route)))


def test_api_key_never_appears_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    route(client_for(lambda r: httpx.Response(200, json=three_distinct_routes())))
    with pytest.raises(ProviderError):
        route(client_for(lambda r: httpx.Response(401)))
    assert KEY not in caplog.text


# -- normalization -------------------------------------------------------------------------
def test_three_distinct_routes_keep_provider_order_and_stable_ids():
    routes, warnings = normalize_routes(three_distinct_routes())
    assert [r.route_id for r in routes] == ["route-1", "route-2", "route-3"]
    assert [r.provider_index for r in routes] == [0, 1, 2]
    assert all(r.timing_source is TimingSource.PROVIDER_PROGRESS for r in routes)
    assert all(r.truck_compatibility is TruckCompatibility.COMPATIBLE for r in routes)
    assert warnings == []


def test_duplicate_alternative_is_dropped_not_counted():
    a = route_payload(straight_points(60))
    routes, warnings = normalize_routes(routes_response(a, a, route_payload(straight_points(30))))
    assert len(routes) == 2 and "duplicated" in warnings[0]


def test_malformed_route_is_omitted_and_reported():
    bad = route_payload(straight_points(10))
    bad["legs"][0]["points"][3] = {"latitude": "x", "longitude": 1}
    routes, warnings = normalize_routes(routes_response(route_payload(straight_points(20)), bad))
    assert len(routes) == 1 and "malformed" in warnings[0]


def test_unsupported_travel_mode_section_marks_route_incompatible():
    payload = route_payload(straight_points(40), travel_modes=[(0, 19, "truck"), (19, 39, "other")])
    (r,), _ = normalize_routes(routes_response(payload))
    assert r.truck_compatibility is TruckCompatibility.INCOMPATIBLE_SECTIONS
    assert r.unsupported_sections[0].travel_mode == "other"
    assert r.unsupported_sections[0].end_distance_m > r.unsupported_sections[0].start_distance_m
    assert any("not fully truck-compatible" in w for w in r.warnings)


def test_missing_or_inconsistent_progress_falls_back_to_labelled_approximation():
    (r,), _ = normalize_routes(
        routes_response(route_payload(straight_points(20), include_progress=False))
    )
    assert r.timing_source is TimingSource.APPROXIMATE_AVERAGE_SPEED
    assert any("approximate" in w for w in r.warnings)
    decreasing = [
        {"pointIndex": 0, "distanceInMeters": 0, "travelTimeInSeconds": 0},
        {"pointIndex": 5, "distanceInMeters": 5000, "travelTimeInSeconds": 300},
        {"pointIndex": 19, "distanceInMeters": 4000, "travelTimeInSeconds": 200},
    ]
    (r2,), _ = normalize_routes(
        routes_response(route_payload(straight_points(20), progress=decreasing))
    )
    assert r2.timing_source is TimingSource.APPROXIMATE_AVERAGE_SPEED
