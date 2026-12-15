"""HTTP contract for /api/geocode and /api/trips/plan with a mocked TomTom transport."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from django.test import Client

from routing.api import views
from routing.domain.units import METERS_PER_MILE
from routing.services.tomtom import TomTomClient
from routing.tests.synthetic import (
    geocode_payload,
    route_payload,
    routes_response,
    straight_points,
    three_distinct_routes,
)

KEY = "unit-test-key-0123456789"


@pytest.fixture
def upstream(monkeypatch):
    """Install a mock TomTom; returns the list of upstream requests made."""
    state = {"handler": lambda r: httpx.Response(200, json=three_distinct_routes()), "calls": []}

    def handler(request):
        state["calls"].append(request)
        return state["handler"](request)

    monkeypatch.setattr(
        views,
        "get_tomtom_client",
        lambda: TomTomClient(
            api_key=KEY, transport=httpx.MockTransport(handler), sleep=lambda s: None
        ),
    )
    return state


def tomorrow_local(hour=8):
    day = datetime.now(ZoneInfo("America/Chicago")).date() + timedelta(days=1)
    return f"{day.isoformat()}T{hour:02d}:00:00"


def plan_body(**overrides):
    body = {
        "origin": {"label": "Chicago, IL", "latitude": 41.883229, "longitude": -87.632398},
        "destination": {"label": "Nashville, TN", "latitude": 36.1663493, "longitude": -86.7790541},
        "departure_local": tomorrow_local(),
        "departure_timezone": "America/Chicago",
        "load_weight_lb": 20000,
        "checkpoint_interval_miles": 25,
    }
    body.update(overrides)
    return body


def post_plan(body):
    return Client().post("/api/trips/plan", body, content_type="application/json")


# -- geocode -------------------------------------------------------------------------------
@pytest.mark.parametrize("q", ["", " ", "a", "x" * 121, "bad\x00query"])
def test_geocode_rejects_invalid_queries_without_upstream_call(upstream, q):
    response = Client().get("/api/geocode", {"q": q})
    assert response.status_code == 400
    assert response.json()["code"] == "validation_error"
    assert upstream["calls"] == []


def test_geocode_returns_all_ambiguous_matches_with_timezones(upstream):
    upstream["handler"] = lambda r: httpx.Response(
        200,
        json=geocode_payload(
            ("Springfield, MO", 37.2155, -93.2924, "Municipality"),
            ("Springfield, IL", 39.7994, -89.6436, "Municipality"),
            ("Springfield, MA", 42.1021, -72.5858, "Municipality"),
        ),
    )
    body = Client().get("/api/geocode", {"q": "Springfield"}).json()
    assert [r["label"] for r in body["results"]] == [
        "Springfield, MO",
        "Springfield, IL",
        "Springfield, MA",
    ]
    assert [r["timezone"] for r in body["results"]] == [
        "America/Chicago",
        "America/Chicago",
        "America/New_York",
    ]
    first = body["results"][0]
    assert first["country_code"] == "US" and first["region"] == "MO" and first["id"] == "id-0"


def test_geocode_no_matches_is_an_empty_list(upstream):
    upstream["handler"] = lambda r: httpx.Response(200, json={"results": []})
    response = Client().get("/api/geocode", {"q": "Nowhereville"})
    assert response.status_code == 200 and response.json()["results"] == []


def test_geocode_timeout_is_sanitized(upstream):
    def slow(request):
        raise httpx.ConnectTimeout("timeout", request=request)

    upstream["handler"] = slow
    response = Client().get("/api/geocode", {"q": "Chicago"})
    assert response.status_code == 504
    assert response.json() == {
        "code": "provider_timeout",
        "message": "The routing provider timed out.",
    }


# -- trip planning -------------------------------------------------------------------------
def test_valid_plan_returns_normalized_routes(upstream):
    response = post_plan(plan_body())
    assert response.status_code == 200
    body = response.json()
    assert body["route_count"] == 3 and body["weather_status"] == "not_implemented"
    assert body["departure_timezone"] == "America/Chicago"
    assert body["departure_at"].endswith("T14:00:00Z")  # 08:00 CST
    assert body["load_weight_lb"] == 20000
    assert body["vehicle"]["routing_weight_kg"] == 24948
    route = body["routes"][0]
    assert route["geometry"]["type"] == "LineString"
    lon, lat = route["geometry"]["coordinates"][0]
    assert (lat, lon) == (36.0, -87.0)  # GeoJSON is [lon, lat]
    cps = route["checkpoints"]
    assert cps[0]["is_origin"] and cps[-1]["is_destination"]
    assert cps[-1]["eta"] == route["arrival_at"]
    assert sum(c["attributed_distance_m"] for c in cps) == pytest.approx(route["distance_m"], abs=1)
    assert route["eligibility_inputs"] == {
        "truck_compatible": True,
        "within_reference_weight": True,
        "provider_timing": True,
    }
    assert "progress" not in route and "legs" not in route  # no raw provider payload


@pytest.mark.parametrize(
    "override",
    [
        {"load_weight_lb": -1},
        {"load_weight_lb": "NaN"},
        {"load_weight_lb": "Infinity"},
        {"checkpoint_interval_miles": 30},
        {"departure_timezone": "Not/AZone"},
        {"departure_local": "2020-01-01T08:00:00"},
        {"origin": {"label": "x", "latitude": 91, "longitude": 0}},
        {"destination": {"label": "same", "latitude": 41.883229, "longitude": -87.632398}},
    ],
)
def test_invalid_plan_input_rejected_without_upstream_call(upstream, override):
    response = post_plan(plan_body(**override))
    assert response.status_code == 400
    assert response.json()["code"] == "validation_error"
    assert upstream["calls"] == []


def test_nonexistent_dst_local_time_is_rejected(upstream):
    response = post_plan(plan_body(departure_local="2027-03-14T02:30:00"))
    assert response.status_code == 400
    assert "does not exist" in str(response.json()["details"])
    assert upstream["calls"] == []


def test_overweight_cargo_is_flagged_not_clamped(upstream):
    body = post_plan(plan_body(load_weight_lb=50_000)).json()
    assert body["load_weight_lb"] == 50000
    assert body["vehicle"]["exceeds_reference_gross_limit"] is True
    assert body["vehicle"]["routing_weight_kg"] == round(85_000 * 0.45359237)
    assert any("exceeds the reference" in w for w in body["warnings"])
    assert body["routes"][0]["eligibility_inputs"]["within_reference_weight"] is False
    assert "vehicleWeight=38555" in str(upstream["calls"][0].url)


def test_fewer_routes_than_requested_are_reported(upstream):
    upstream["handler"] = lambda r: httpx.Response(
        200, json=routes_response(route_payload(straight_points(50)))
    )
    body = post_plan(plan_body()).json()
    assert body["route_count"] == 1
    assert any("1 distinct route(s) of the 3 requested" in w for w in body["warnings"])


@pytest.mark.parametrize(
    ("upstream_response", "status", "code"),
    [
        (httpx.Response(401), 502, "provider_auth_failed"),
        (
            httpx.Response(403, json={"detailedError": {"code": "Forbidden"}}),
            502,
            "provider_auth_failed",
        ),
        (httpx.Response(429, headers={"Retry-After": "30"}), 503, "provider_rate_limited"),
        (
            httpx.Response(400, json={"detailedError": {"code": "NO_ROUTE_FOUND"}}),
            422,
            "no_route",
        ),
        (httpx.Response(200, json={"routes": "nope"}), 502, "provider_invalid_response"),
    ],
)
def test_provider_failures_are_mapped_and_sanitized(upstream, upstream_response, status, code):
    upstream["handler"] = lambda r: upstream_response
    response = post_plan(plan_body())
    assert response.status_code == status
    assert response.json()["code"] == code
    raw = response.content.decode()
    assert KEY not in raw and "api.tomtom.com" not in raw and "Traceback" not in raw
    if code == "provider_rate_limited":
        assert response["Retry-After"] == "30"


def test_checkpoint_spacing_in_response_uses_exact_mile_conversion(upstream):
    body = post_plan(plan_body(checkpoint_interval_miles=10)).json()
    cps = body["routes"][2]["checkpoints"]
    assert cps[1]["distance_m"] == pytest.approx(10 * METERS_PER_MILE, abs=0.1)
    assert cps[1]["distance_miles"] == 10.0
