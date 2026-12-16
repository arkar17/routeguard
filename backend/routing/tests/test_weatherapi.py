"""WeatherAPI.com adapter: parsing, units, precipitation semantics, coverage and resilience.
Mock transport only; no real key is used."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from django.test import override_settings

from routing.api import views
from routing.domain.weather import match_forecast
from routing.services.budget import weatherapi_budget
from routing.services.weatherapi import WeatherApiClient

NOW = datetime(2026, 12, 16, 9, 30, tzinfo=UTC)
MIDNIGHT_CHICAGO = datetime(2026, 12, 16, 6, tzinfo=UTC)  # 00:00 CST
KEY = "test-key-not-real"


def payload(lat=41.88, lon=-87.63, start=MIDNIGHT_CHICAGO, hours=72, over=None):
    """72 hourly records from local midnight, like the free plan's days=3."""
    hrs = []
    for i in range(hours):
        t = start + timedelta(hours=i)
        h = {
            "time_epoch": int(t.timestamp()),
            "wind_mph": 10.0,
            "gust_mph": 20.0,
            "precip_mm": 0.0,
            "snow_cm": 0.0,
        }
        h.update((over or {}).get(i, {}))
        hrs.append(h)
    days = [{"hour": hrs[d * 24 : (d + 1) * 24]} for d in range(-(-hours // 24))]
    return {
        "location": {"lat": lat, "lon": lon, "tz_id": "America/Chicago"},
        "forecast": {"forecastday": days},
    }


def client(handler, now=NOW, sleeps=None):
    return WeatherApiClient(
        api_key=KEY,
        transport=httpx.MockTransport(handler),
        sleep=(sleeps.append if sleeps is not None else lambda s: None),
        now=lambda: now,
    )


def ok(body=None, counter=None):
    def handler(request):
        if counter is not None:
            counter.append(request)
        q = request.url.params["q"].split(",")
        return httpx.Response(200, json=body or payload(float(q[0]), float(q[1])))

    return handler


ETA = datetime(2026, 12, 17, 14, tzinfo=UTC)
P = (41.88, -87.63)


def test_units_and_utc_timestamps():
    body = payload(
        over={32: {"wind_mph": 46.0, "gust_mph": 61.0, "precip_mm": 2.54, "snow_cm": 2.54}}
    )
    res = client(ok(body)).fetch([P], [ETA])
    s = res.series[0]
    assert res.http_requests == 1 and not res.errors
    assert all(t.tzinfo == UTC for t in s.times)
    m = match_forecast(s, ETA)  # record 32 = 2026-12-17 14:00 UTC
    assert m.wind_mph == 46.0 and m.gust_mph == 61.0
    assert m.rain_in_per_hour == pytest.approx(0.1) and m.snow_in_per_hour == pytest.approx(1.0)


def test_precipitation_uses_larger_of_adjacent_hours_never_less():
    # Provider labelling (start vs end of hour) is undocumented: record T takes max(T-1h, T).
    body = payload(over={31: {"precip_mm": 5.08}, 32: {"precip_mm": 0.0}})
    s = client(ok(body)).fetch([P], [ETA, ETA + timedelta(hours=1)]).series[0]
    assert match_forecast(s, ETA).rain_in_per_hour == pytest.approx(0.2)  # from T-1h
    assert match_forecast(s, ETA + timedelta(hours=1)).rain_in_per_hour == 0.0


def test_total_precipitation_including_snow_is_used_as_rain_upper_bound():
    # A snow hour: precip_mm includes snow water equivalent (verified live); kept, not zeroed.
    body = payload(
        over={31: {"precip_mm": 1.4, "snow_cm": 1.0}, 32: {"precip_mm": 1.4, "snow_cm": 1.0}}
    )
    m = match_forecast(client(ok(body)).fetch([P], [ETA]).series[0], ETA)
    assert m.rain_in_per_hour == pytest.approx(1.4 / 25.4)
    assert m.snow_in_per_hour == pytest.approx(1.0 / 2.54)


def test_missing_values_are_unknown_not_zero():
    body = payload(over={32: {"precip_mm": None, "wind_mph": None}})
    body["forecast"]["forecastday"][1]["hour"][9].pop("snow_cm")  # record 33
    s = client(ok(body)).fetch([P], [ETA]).series[0]
    m = match_forecast(s, ETA)
    assert m.rain_in_per_hour is None and m.wind_mph is None and not m.complete
    assert match_forecast(s, ETA + timedelta(hours=1)).snow_in_per_hour is None


def test_eta_beyond_coverage_is_unknown():
    late = MIDNIGHT_CHICAGO + timedelta(hours=75)
    s = client(ok()).fetch([P], [ETA, late]).series[0]
    assert not match_forecast(s, late).complete and match_forecast(s, ETA).complete


def test_corridor_49_frames_covered_even_at_local_2300():
    now = MIDNIGHT_CHICAGO + timedelta(hours=23, minutes=40)  # 23:40 local, worst case
    h0 = now.replace(minute=0)
    frames = [h0 + timedelta(hours=h) for h in range(49)]
    s = client(ok(), now=now).fetch([P], [frames[0], frames[-1]]).series[0]
    assert all(match_forecast(s, t).complete for t in frames)


def test_rate_limit_respects_retry_after_and_pauses_provider():
    calls = []

    def refuse(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "120"}, json={"error": {"code": 0}})

    first = client(refuse).fetch([P, (40.0, -86.0)], [ETA])
    assert "weather_rate_limited" in first.errors and first.failed_locations == 2
    sent = len(calls)
    assert sent <= 2
    second = client(ok()).fetch([P], [ETA])  # still inside Retry-After: nothing sent
    assert second.http_requests == 0 and second.errors == ["weather_rate_limited"]
    later = client(ok(), now=NOW + timedelta(seconds=121)).fetch([P], [ETA])
    assert later.series[0] is not None


def test_monthly_quota_and_invalid_key_errors():
    quota = client(
        lambda r: httpx.Response(403, json={"error": {"code": 2007, "message": "quota"}})
    )
    assert quota.fetch([P], [ETA]).errors == ["weather_rate_limited"]
    bad = client(
        lambda r: httpx.Response(401, json={"error": {"code": 2006, "message": "invalid"}}),
        now=NOW + timedelta(days=1),
    )
    assert bad.fetch([P], [ETA]).errors == ["weather_not_configured"]


def test_unknown_location_fails_only_that_location():
    def handler(request):
        if request.url.params["q"].startswith("0.0000"):
            return httpx.Response(400, json={"error": {"code": 1006, "message": "No location"}})
        return ok()(request)

    res = client(handler).fetch([P, (0.0, -160.0)], [ETA])
    assert res.series[0] is not None and res.series[1] is None and res.failed_locations == 1


def test_server_error_is_retried_once():
    state = {"n": 0}

    def flaky(request):
        state["n"] += 1
        return httpx.Response(503) if state["n"] == 1 else ok()(request)

    res = client(flaky).fetch([P], [ETA])
    assert res.http_requests == 2 and res.series[0] is not None


def test_mismatched_location_is_rejected():
    res = client(ok(payload(lat=10.0, lon=10.0))).fetch([P], [ETA])
    assert res.series[0] is None and res.failed_locations == 1


def test_cache_avoids_repeat_requests_and_budget_is_reserved_first():
    calls = []
    client(ok(counter=calls)).fetch([P], [ETA])
    client(ok(counter=calls)).fetch([P], [ETA])
    assert len(calls) == 1 and weatherapi_budget().used(60) == 1


@override_settings(ROUTEGUARD_BUDGETS={"weatherapi_requests": {60: 1}})
def test_budget_refuses_before_any_request():
    calls = []
    res = client(ok(counter=calls)).fetch([P, (40.0, -86.0)], [ETA])
    assert calls == [] and res.errors == ["weather_budget_exhausted"]


def test_missing_key_sends_nothing():
    calls = []
    c = WeatherApiClient(
        api_key="", transport=httpx.MockTransport(ok(counter=calls)), now=lambda: NOW
    )
    assert c.fetch([P], [ETA]).errors == ["weather_not_configured"] and calls == []


def test_key_is_never_logged(caplog):
    client(lambda r: httpx.Response(500)).fetch([P], [ETA])
    client(
        lambda r: httpx.Response(429, json={"error": {"code": 0}}), now=NOW + timedelta(days=2)
    ).fetch([P], [ETA])
    assert caplog.records and KEY not in caplog.text


@override_settings(ROUTEGUARD_WEATHER_PROVIDER="weatherapi", WEATHERAPI_API_KEY=KEY)
def test_provider_selection_and_attribution(monkeypatch):
    monkeypatch.undo()  # use the real factory (no request is made here)
    c = views.get_weather_client()
    assert isinstance(c, WeatherApiClient) and c.attribution == "Powered by WeatherAPI.com"
