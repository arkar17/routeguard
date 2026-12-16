"""Open-Meteo client: batching, mapping, validation and resilience (mock transport only)."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from routing.services import openmeteo
from routing.services.budget import openmeteo_budget
from routing.services.openmeteo import OpenMeteoClient, WeatherBudgetExceeded, forecast_window
from routing.tests.synthetic import openmeteo_handler

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
ETAS = [datetime(2026, 12, 16, 14, 0, tzinfo=UTC), datetime(2026, 12, 16, 21, 16, 11, tzinfo=UTC)]


def client(handler, sleeps=None):
    return OpenMeteoClient(
        transport=httpx.MockTransport(handler),
        sleep=(sleeps.append if sleeps is not None else lambda s: None),
        now=lambda: NOW,
    )


def points(n):
    return [(36.0 + i * 0.05, -87.0 - i * 0.03) for i in range(n)]


def test_window_covers_preceding_interval_and_trailing_hour_only():
    start, end = forecast_window(ETAS, NOW)
    assert start == datetime(2026, 12, 16, 13, tzinfo=UTC)
    assert end == datetime(2026, 12, 16, 22, tzinfo=UTC)


def test_window_is_clipped_to_horizon():
    far = [NOW + timedelta(days=20)]
    assert forecast_window(far, NOW) is None


def test_multi_location_request_is_normalized_and_mapped_in_order():
    calls = []
    wx = lambda lat, lon, t: (lat, 2.54, 2.54, 2.54)  # noqa: E731 - wind encodes location
    result = client(openmeteo_handler(wx, calls=calls)).fetch(points(3), ETAS)
    assert result.http_requests == 1 and result.failed_locations == 0
    q = calls[0].url.params
    assert q["hourly"] == "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall"
    assert q["timezone"] == "GMT" and q["start_hour"] == "2026-12-16T13:00"
    for (lat, _), s in zip(points(3), result.series, strict=True):
        assert s.wind_mph[0] == pytest.approx(lat / 1.609344)
        assert s.rain_in[0] == pytest.approx(0.2)  # 2.54 mm rain + 2.54 mm showers
        assert s.snow_in[0] == pytest.approx(1.0)  # 2.54 cm


def test_locations_are_batched_with_bounded_size(monkeypatch):
    monkeypatch.setattr(openmeteo, "BATCH_SIZE", 4)
    calls = []
    result = client(openmeteo_handler(calls=calls)).fetch(points(10), ETAS)
    sizes = sorted(len(c.url.params["latitude"].split(",")) for c in calls)
    assert sizes == [2, 4, 4] and result.http_requests == 3 and all(result.series)


def test_order_and_location_id_disagreement_is_rejected_not_remapped():
    def shuffled(request):
        objs = openmeteo_handler(lambda lat, lon, t: (lat, 0, 0, 0))(request).json()
        return httpx.Response(200, json=[objs[0], objs[2], objs[1]])

    result = client(shuffled).fetch(points(3), ETAS)
    assert result.series[0] is not None
    assert result.series[1] is None and result.series[2] is None
    assert result.failed_locations == 2


def test_mismatched_grid_cell_is_rejected_for_that_location_only():
    def far(request):
        objs = openmeteo_handler()(request).json()
        objs[1]["latitude"] += 3
        return httpx.Response(200, json=objs)

    result = client(far).fetch(points(3), ETAS)
    assert result.series[1] is None and result.series[0] and result.series[2]
    assert result.failed_locations == 1


@pytest.mark.parametrize(
    "mutate",
    [
        lambda o: o["hourly_units"].update(rain="inch/h"),
        lambda o: o["hourly_units"].update(snowfall="mm"),
        lambda o: o["hourly"].pop("showers"),
        lambda o: o["hourly"]["wind_speed_10m"].pop(),
        lambda o: o["hourly"]["rain"].__setitem__(0, -1),
        lambda o: o["hourly"].update(time=list(reversed(o["hourly"]["time"]))),
    ],
)
def test_malformed_location_is_unknown_not_guessed(mutate):
    def bad(request):
        objs = openmeteo_handler()(request).json()
        mutate(objs[0])
        return httpx.Response(200, json=objs)

    result = client(bad).fetch(points(2), ETAS)
    assert result.series[0] is None and result.series[1] is not None


def test_wrong_object_count_fails_whole_batch():
    result = client(lambda r: httpx.Response(200, json=[{}])).fetch(points(2), ETAS)
    assert result.series == [None, None] and "weather_invalid_response" in result.errors


def test_null_values_survive_normalization_as_unknown():
    result = client(openmeteo_handler(lambda la, lo, t: (None, 0, None, 0))).fetch(points(1), ETAS)
    s = result.series[0]
    assert s.wind_mph[0] is None and s.rain_in[0] is None and s.snow_in[0] == 0


def test_429_short_retry_after_is_retried_once():
    sleeps, state = [], {"n": 0}

    def handler(request):
        state["n"] += 1
        if state["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return openmeteo_handler()(request)

    result = client(handler, sleeps).fetch(points(2), ETAS)
    assert sleeps == [1.0] and result.http_requests == 2 and all(result.series)


def test_429_long_retry_after_is_not_retried(caplog):
    body = {"error": True, "reason": "Daily API request limit exceeded."}
    result = client(lambda r: httpx.Response(429, headers={"Retry-After": "60"}, json=body)).fetch(
        points(2), ETAS
    )
    assert result.http_requests == 1 and result.errors == ["weather_rate_limited"]
    # The provider's reason is logged so an operator can tell which limit was hit.
    assert "Daily API request limit exceeded." in caplog.text


def test_timeout_is_retried_once_then_reported():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    result = client(handler).fetch(points(2), ETAS)
    assert result.http_requests == 2 and result.errors == ["weather_timeout"]
    assert result.failed_locations == 2


def test_client_error_is_not_retried():
    result = client(lambda r: httpx.Response(400, json={"error": True})).fetch(points(2), ETAS)
    assert result.http_requests == 1 and result.errors == ["weather_rejected_request"]


def test_partial_batch_failure_keeps_other_batches(monkeypatch):
    monkeypatch.setattr(openmeteo, "BATCH_SIZE", 2)

    def handler(request):
        if request.url.params["latitude"].startswith("36.1"):
            return httpx.Response(503)
        return openmeteo_handler()(request)

    result = client(handler).fetch(points(4), ETAS)
    assert [s is not None for s in result.series] == [True, True, False, False]


def test_budget_is_enforced_before_any_request(monkeypatch):
    monkeypatch.setattr(openmeteo, "MAX_LOCATIONS_PER_TRIP", 3)
    with pytest.raises(WeatherBudgetExceeded):
        client(lambda r: pytest.fail("no request expected")).fetch(points(4), ETAS)


def test_duplicate_or_missing_location_ids_never_reassign_forecasts():
    def broken(request):
        objs = openmeteo_handler(lambda lat, lon, t: (lat, 0, 0, 0))(request).json()
        objs[1]["location_id"] = 2  # claims the third slot
        del objs[2]["location_id"]  # third object no longer identifies itself
        return httpx.Response(200, json=objs)

    result = client(broken).fetch(points(3), ETAS)
    # Points are 0.05 deg apart, well inside the grid tolerance, so only the order/id
    # agreement check prevents a forecast being assigned to the wrong checkpoint.
    assert result.series[1] is None and result.series[2] is None
    assert result.series[0].wind_mph[0] == pytest.approx(points(3)[0][0] / 1.609344)


def test_grid_cell_may_differ_from_requested_point_within_tolerance():
    def snapped(request):
        objs = openmeteo_handler()(request).json()
        objs[0]["latitude"] += 0.2  # 0.25 deg model grid / neighbour cell selection
        return httpx.Response(200, json=objs)

    assert client(snapped).fetch(points(2), ETAS).series[0] is not None


def test_long_429_pauses_open_meteo_until_retry_after():
    calls = {"n": 0}

    def refuse(request):
        calls["n"] += 1
        return httpx.Response(429, headers={"Retry-After": "53282"}, json={"reason": "Daily"})

    first = client(refuse).fetch(points(250), ETAS)  # 3 batches of <= 100
    # The first batch's 429 stops the remaining batches (sequential, no extra calls).
    assert calls["n"] == 1 and first.http_requests == 1
    assert first.failed_locations == 250 and "weather_rate_limited" in first.errors
    used = openmeteo_budget().used(60)
    # A later request (e.g. the corridor) is refused locally: no call, no budget spent.
    second = client(refuse).fetch(points(5), ETAS)
    assert calls["n"] == 1 and second.http_requests == 0
    assert second.errors == ["weather_rate_limited"] and openmeteo_budget().used(60) == used


def test_cooldown_ends_after_retry_after():
    client(lambda r: httpx.Response(429, headers={"Retry-After": "120"})).fetch(points(1), ETAS)
    later = OpenMeteoClient(
        transport=httpx.MockTransport(openmeteo_handler()),
        sleep=lambda s: None,
        now=lambda: NOW + timedelta(seconds=121),
    )
    assert all(later.fetch(points(2), ETAS).series)
