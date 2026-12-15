"""HTTP contract for /api/geocode and /api/trips/plan with a mocked TomTom transport."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from django.test import Client

from routing.api import views
from routing.domain.units import METERS_PER_MILE
from routing.services.openmeteo import OpenMeteoClient
from routing.services.tomtom import TomTomClient
from routing.tests.synthetic import (
    geocode_payload,
    openmeteo_handler,
    route_payload,
    routes_response,
    straight_points,
    three_distinct_routes,
)

KEY = "unit-test-key-0123456789"


@pytest.fixture
def upstream(monkeypatch):
    """Install a mock TomTom and synthetic calm weather; returns the shared state."""
    state = {
        "handler": lambda r: httpx.Response(200, json=three_distinct_routes()),
        "calls": [],
        "weather": lambda lat, lon, t: (16.0, 0.0, 0.0, 0.0),
        "weather_http": None,  # optional raw handler override
        "weather_calls": [],
    }

    def weather_handler(request):
        if state["weather_http"]:
            state["weather_calls"].append(request)
            return state["weather_http"](request)
        return openmeteo_handler(lambda *a: state["weather"](*a), calls=state["weather_calls"])(
            request
        )

    # Synthetic routes depart 2026-12-16T14:00Z; pin "now" so the forecast horizon is stable.
    monkeypatch.setattr(
        views,
        "get_weather_client",
        lambda: OpenMeteoClient(
            transport=httpx.MockTransport(weather_handler),
            sleep=lambda s: None,
            now=lambda: datetime(2026, 12, 15, 12, tzinfo=UTC),
        ),
    )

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
    assert body["route_count"] == 3 and body["weather_status"] == "complete"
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


# --- G3: weather analysis and recommendation -----------------------------------------------


def test_full_analysis_returns_risk_and_recommendation(upstream):
    body = post_plan(plan_body()).json()
    assert body["weather_status"] == "complete" and body["mode"] == "live"
    coords = {(c["latitude"], c["longitude"]) for r in body["routes"] for c in r["checkpoints"]}
    assert body["weather"]["unique_locations"] == len(coords)
    assert body["weather"]["http_requests"] == len(upstream["weather_calls"]) == 1
    assert "Open-Meteo" in body["weather"]["provider"]
    rec = body["recommendation"]
    assert rec["status"] == "recommended" and body["recommended_route_id"] == rec["route_id"]
    assert len(rec["ranking"]) == 3
    for route in body["routes"]:
        summary = route["risk_summary"]
        assert sum(summary["distance_m"].values()) == pytest.approx(route["distance_m"], abs=1)
        assert summary["distance_m"]["low"] == pytest.approx(route["distance_m"], abs=1)
        assert summary["average_risk"] == 0 and summary["weather_coverage"] == 1
        assert route["eligibility"]["eligible"] and route["eligibility"]["rank"] >= 1
        cp = route["checkpoints"][1]
        assert cp["weather"]["wind_speed_mph"] == pytest.approx(16 / 1.609344, abs=0.01)
        assert cp["risk"]["combined"] == "low" and cp["weather"]["complete"]
    # Calm everywhere: exposure ties, so the shortest travel time decides.
    fastest = min(body["routes"], key=lambda r: r["duration_s"])
    assert rec["route_id"] == fastest["route_id"] and "shorter travel time" in rec["explanation"]


def test_riskier_fastest_route_is_not_recommended(upstream):
    body = post_plan(plan_body()).json()
    fastest = min(body["routes"], key=lambda r: r["duration_s"])
    fast_lon = fastest["checkpoints"][2]["longitude"]
    lat = fastest["checkpoints"][2]["latitude"]
    # Severe wind (50 mph = 80.47 km/h) only at one checkpoint of the fastest route.
    upstream["weather"] = lambda la, lo, t: (
        (80.47, 0, 0, 0) if abs(la - lat) < 1e-5 and abs(lo - fast_lon) < 1e-5 else (16.0, 0, 0, 0)
    )
    body = post_plan(plan_body()).json()
    rec = body["recommendation"]
    assert rec["route_id"] != fastest["route_id"]
    assert f"{fastest['name']} is faster but has more Severe-risk miles" in rec["explanation"]
    route = next(r for r in body["routes"] if r["route_id"] == fastest["route_id"])
    assert route["risk_summary"]["distance_m"]["severe"] > 0 and route["eligibility"]["eligible"]


def test_cargo_escalation_to_no_travel_blocks_recommendation(upstream):
    upstream["weather"] = lambda la, lo, t: (80.47, 0, 0, 0)  # 50 mph everywhere
    body = post_plan(plan_body(load_weight_lb=30001)).json()
    assert body["recommended_route_id"] is None
    assert body["recommendation"]["status"] == "none_eligible"
    cp = body["routes"][0]["checkpoints"][0]
    assert cp["risk"]["wind_base"] == "severe" and cp["risk"]["wind"] == "no_travel"
    assert cp["risk"]["cargo_escalated"] and "30,000" in cp["risk"]["escalation_reason"]
    for route in body["routes"]:
        assert not route["eligibility"]["eligible"]
        assert "NO_TRAVEL_WEATHER" in [r["code"] for r in route["eligibility"]["reasons"]]
    # Exactly 30,000 lb is not escalated: Severe but eligible.
    body = post_plan(plan_body(load_weight_lb=30000)).json()
    assert body["recommendation"]["status"] == "recommended"


def test_weather_failure_keeps_routes_without_recommendation(upstream):
    upstream["weather_http"] = lambda r: httpx.Response(503)
    response = post_plan(plan_body())
    body = response.json()
    assert response.status_code == 200 and body["route_count"] == 3
    assert body["weather_status"] == "unavailable" and body["recommended_route_id"] is None
    assert len(upstream["weather_calls"]) == 2  # one retry, bounded
    route = body["routes"][0]
    assert route["geometry"]["coordinates"] and route["risk_summary"]["average_risk"] is None
    assert route["risk_summary"]["distance_m"]["low"] == 0
    assert route["checkpoints"][-1]["risk"]["combined"] == "unknown"
    assert any("Unknown, not Low" in w for w in body["warnings"])
    assert "INCOMPLETE_WEATHER" in [r["code"] for r in route["eligibility"]["reasons"]]


def test_partial_forecast_coverage_is_unknown_not_low(upstream):
    # Values missing after 14:00Z: later checkpoints become Unknown.
    cutoff = datetime(2026, 12, 16, 14, tzinfo=UTC).timestamp()  # routes take < 1 h
    upstream["weather"] = lambda la, lo, t: (
        (16.0, 0, 0, 0) if t <= cutoff else (None, None, None, None)
    )
    body = post_plan(plan_body()).json()
    assert body["weather_status"] == "partial" and body["recommended_route_id"] is None
    summary = body["routes"][0]["risk_summary"]
    assert summary["distance_m"]["unknown"] > 0 and summary["distance_m"]["low"] > 0
    assert 0 < summary["weather_coverage"] < 1 and summary["average_risk"] is None


def test_overweight_route_is_never_recommended(upstream):
    body = post_plan(plan_body(load_weight_lb=50000)).json()
    assert body["recommended_route_id"] is None
    codes = [r["code"] for r in body["routes"][0]["eligibility"]["reasons"]]
    assert codes == ["REFERENCE_VEHICLE_OVERWEIGHT"]


def test_invalid_input_makes_no_weather_request(upstream):
    post_plan(plan_body(load_weight_lb=-1))
    assert upstream["weather_calls"] == [] and upstream["calls"] == []


def test_weather_requests_carry_no_tomtom_key(upstream):
    post_plan(plan_body())
    assert all(KEY not in str(r.url) for r in upstream["weather_calls"])
