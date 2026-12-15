"""Corridor forecast frames, risk reuse and the /api/weather/corridor contract."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from django.test import Client

from routing import demo
from routing.api import views
from routing.domain.models import LatLon
from routing.services.corridor_weather import corridor_forecast
from routing.services.openmeteo import OpenMeteoClient
from routing.tests.synthetic import openmeteo_handler

NOW = datetime(2026, 12, 15, 12, 37, 5, tzinfo=UTC)
ROUTE = [[-87.65 + 0.87 * i / 99, 41.85 - 5.68 * i / 99] for i in range(100)]  # [lon, lat]


def om_client(handler):
    return OpenMeteoClient(
        transport=httpx.MockTransport(handler), sleep=lambda s: None, now=lambda: NOW
    )


def forecast(handler, cargo=20_000):
    pts = [[LatLon(lat, lon) for lon, lat in ROUTE]]
    return corridor_forecast(pts, cargo, om_client(handler), NOW)


def test_frames_are_49_hours_from_the_current_utc_hour():
    calls = []
    fc = forecast(openmeteo_handler(calls=calls))
    assert fc.reference_at == datetime(2026, 12, 15, 12, tzinfo=UTC)
    assert len(fc.frame_times) == 49
    assert fc.frame_times[0] == fc.reference_at and fc.frame_times[
        48
    ] == fc.reference_at + timedelta(hours=48)
    # Window starts one hour earlier so hour 0 has its precipitation interval.
    q = calls[0].url.params
    assert q["start_hour"] == "2026-12-15T11:00" and q["end_hour"] == "2026-12-17T12:00"
    assert fc.status == "complete" and all(len(s.risk) == 49 for s in fc.series)
    assert fc.http_requests == len(calls) == -(-len(fc.corridor.cells) // 100)


def wx_by_hour(t_unix):
    return datetime.fromtimestamp(t_unix, UTC).hour


def test_cell_risk_reuses_units_thresholds_and_cargo_escalation():
    # 80.5 km/h = 50.0 mph: Severe alone, No Travel above 30,000 lb.
    handler = openmeteo_handler(lambda lat, lon, t: (80.4672, 0.0, 0.0, 0.0))
    assert {s.risk[10] for s in forecast(handler, 20_000).series} == {3}
    fc = forecast(handler, 35_000)
    assert {s.risk[10] for s in fc.series} == {4}
    assert fc.series[0].wind_mph[10] == pytest.approx(50.0, abs=0.01)


def test_rain_plus_showers_and_snow_depth_units():
    handler = openmeteo_handler(lambda lat, lon, t: (10.0, 5.08, 2.54, 1.27))  # mm, mm, cm
    s = forecast(handler).series[0]
    assert s.rain_in[5] == pytest.approx(0.3) and s.snow_in[5] == pytest.approx(0.5)
    assert s.risk[5] == 2  # 0.3 in/h rain is High


def test_missing_values_stay_unknown_and_known_no_travel_stands():
    def handler_fn(lat, lon, t):
        h = wx_by_hour(t)
        if h == 14:
            return (10.0, None, 0.0, 0.0)  # rain missing, wind calm: Unknown, never Low
        if h == 15:
            return (100.0, None, 0.0, 0.0)  # 62 mph: No Travel despite missing rain
        return (10.0, 0.0, 0.0, 0.0)

    fc = forecast(openmeteo_handler(handler_fn))
    s = fc.series[0]
    assert s.risk[2] is None and s.rain_in[2] is None and s.wind_mph[2] is not None  # 14:00
    assert s.risk[3] == 4  # 15:00
    assert s.risk[0] == 0 and fc.status == "partial" and fc.warnings


# --- API --------------------------------------------------------------------------------


def post(body, **extra):
    return Client().post(
        "/api/weather/corridor", data=json.dumps(body), content_type="application/json", **extra
    )


def body(**over):
    return {"routes": [{"coordinates": ROUTE}], "load_weight_lb": 20_000, **over}


@pytest.fixture
def weather(monkeypatch):
    state = {"calls": []}

    def use(handler):
        monkeypatch.setattr(views, "get_weather_client", lambda: om_client(handler))

    use(openmeteo_handler(calls=state["calls"]))
    state["use"] = use
    return state


def test_valid_request_returns_compact_aligned_contract(weather):
    r = post(body())
    assert r.status_code == 200
    b = r.json()
    assert b["mode"] == "live" and b["forecast_hours"] == list(range(49))
    assert b["forecast_reference_at"].endswith("Z") and b["retrieved_at"].endswith("Z")
    assert b["forecast_reference_at"] == b["frame_times"][0]
    n = b["sampling"]["cell_count"]
    feats = b["geometry"]["features"]
    assert len(feats) == len(b["cells"]) == n == b["request"]["locations"]
    assert [f["id"] for f in feats] == list(range(n))
    assert [f["properties"]["cell_id"] for f in feats] == [c["id"] for c in b["cells"]]
    for c in b["cells"]:
        assert "geometry" not in c
        for key in ("wind_mph", "rain_in_per_hour", "snow_in_per_hour", "risk"):
            assert len(c[key]) == 49
    assert (
        b["request"]["http_requests"] == len(weather["calls"])
        and b["request"]["hours_requested"] == 50
    )
    assert b["attribution"].startswith("Weather data by Open-Meteo")


def test_missing_values_are_null_not_zero(weather):
    weather["use"](openmeteo_handler(lambda lat, lon, t: (None, None, 0.0, None)))
    b = post(body()).json()
    c = b["cells"][0]
    assert c["wind_mph"][3] is None and c["snow_in_per_hour"][3] is None and c["risk"][3] is None
    assert b["weather_status"] == "unavailable"


@pytest.mark.parametrize(
    "bad",
    [
        {"routes": []},
        {"routes": [{"coordinates": ROUTE}] * 4},
        {"routes": [{"coordinates": [[0, 0]]}]},
        {"routes": [{"coordinates": [[200, 40], [201, 41]]}]},
        {"routes": [{"coordinates": [[-87, 95], [-87, 96]]}]},
        {"routes": [{"coordinates": [[-87, 40, 1], [-86, 41]]}]},
        {"routes": [{"coordinates": [[-87, 40]] * 5_001}]},
        {"load_weight_lb": -1},
        {"load_weight_lb": 1e9},
        {"load_weight_lb": "heavy"},
    ],
)
def test_invalid_input_is_rejected_before_any_upstream_call(weather, bad):
    r = post(body(**bad))
    assert r.status_code == 400 and r.json()["code"] == "validation_error"
    assert weather["calls"] == []


def test_unsupported_extent_is_422_without_upstream_call(weather):
    # Bounding-box diagonal ~6,300 km (> 5,000 km limit).
    coast = [[-125.0 + 65.0 * i / 99, 30.0 + 25.0 * i / 99] for i in range(100)]
    r = post(body(routes=[{"coordinates": coast}]))
    assert r.status_code == 422 and r.json()["code"] == "corridor_unsupported"
    assert weather["calls"] == []


def test_oversized_body_is_413_without_upstream_call(weather):
    r = post(body(padding="x" * 700_000))
    assert r.status_code == 413 and weather["calls"] == []


@pytest.mark.parametrize(
    ("response", "status", "message"),
    [
        (httpx.TimeoutException, 503, "temporarily unavailable"),
        (
            httpx.Response(
                429, headers={"Retry-After": "60"}, text="Daily API request limit exceeded"
            ),
            503,
            "rate limit",
        ),
        (
            httpx.Response(
                500, text="Traceback: secret internals at https://api.open-meteo.com/v1"
            ),
            503,
            "temporarily unavailable",
        ),
    ],
)
def test_provider_failures_are_sanitized_and_retryable(weather, response, status, message):
    def handler(request):
        if response is httpx.TimeoutException:
            raise httpx.ReadTimeout("slow", request=request)
        return response

    weather["use"](handler)
    r = post(body())
    assert r.status_code == status
    text = r.text
    assert message in r.json()["message"]
    for leak in ("open-meteo.com", "Traceback", "limit exceeded", "latitude="):
        assert leak not in text


def test_partial_batch_failure_keeps_available_cells(weather, monkeypatch):
    from routing.services import openmeteo

    monkeypatch.setattr(openmeteo, "BATCH_SIZE", 40)
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return openmeteo_handler()(request)
        return httpx.Response(500)

    weather["use"](handler)
    b = post(body()).json()
    assert b["sampling"]["cell_count"] > 40 and b["weather_status"] == "partial"
    assert b["request"]["http_requests"] >= 2
    risks = [c["risk"][0] for c in b["cells"]]
    assert risks[:40] == [0] * 40 and set(risks[40:]) == {None}


def test_demo_corridor_is_labelled_varied_and_provider_free(monkeypatch):
    monkeypatch.setattr(views, "get_weather_client", lambda: pytest.fail("Open-Meteo used"))
    monkeypatch.setattr(views, "get_tomtom_client", lambda: pytest.fail("TomTom used"))
    r = Client().get("/api/demo/corridor", {"name": "mixed-risk"})
    b = r.json()
    assert r.status_code == 200 and b["mode"] == "demo" and b["retrieved_at"] is None
    assert b["request"]["http_requests"] == 0 and "Simulated" in b["attribution"]
    levels = {v for c in b["cells"] for v in c["risk"]}
    assert levels == {0, 1, 2, 3, 4, None}
    frames = {tuple(c["risk"][h] for c in b["cells"]) for h in range(49)}
    assert len(frames) > 5  # weather changes over the timeline
    assert Client().get("/api/demo/corridor", {"name": "nope"}).status_code == 400


def test_demo_route_risk_is_unchanged_by_corridor_weather():
    """The scenario zones are at full strength throughout the trip window."""
    body = Client().get("/api/demo/scenario", {"name": "mixed-risk"}).json()
    a, b, c = body["routes"]
    assert body["recommended_route_id"] == a["route_id"]
    dep = datetime.fromisoformat(body["departure_at"].replace("Z", "+00:00"))
    for route in body["routes"]:
        for cp in route["checkpoints"]:
            eta = datetime.fromisoformat(cp["eta"].replace("Z", "+00:00"))
            assert (
                demo.TRIP_WINDOW_H[0] <= (eta - dep) / timedelta(hours=1) <= demo.TRIP_WINDOW_H[1]
            )


@pytest.mark.parametrize("hour_of_day", range(24))
def test_demo_hours_0_24_48_are_visibly_different(monkeypatch, hour_of_day):
    """Regression (G6): the synthetic storm used to repeat every 24 h."""
    from routing.api import views as v

    fixed = datetime(2026, 12, 15, hour_of_day, 20, tzinfo=UTC)

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed

    monkeypatch.setattr(v, "datetime", FixedDatetime)
    b = Client().get("/api/demo/corridor", {"name": "mixed-risk"}).json()
    frames = [tuple(c["risk"][h] for c in b["cells"]) for h in (0, 24, 48)]
    assert len(set(frames)) == 3
