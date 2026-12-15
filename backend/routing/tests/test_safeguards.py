"""G6 safeguards: client throttling identity, server-wide provider budgets, request bounds."""

import json
import threading

import httpx
import pytest
from django.test import Client, override_settings
from rest_framework.throttling import ScopedRateThrottle

from routing.services import budget
from routing.services.budget import UsageBudget
from routing.tests.synthetic import openmeteo_handler
from routing.tests.test_api_trips import plan_body, post_plan, upstream  # noqa: F401
from routing.tests.test_corridor_weather import ROUTE, om_client

# --- Per-client throttling ------------------------------------------------------------------


@pytest.fixture
def demo_limit_3(monkeypatch):
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES", {"demo": "3/min"})
    from django.core.cache import cache

    cache.clear()


def test_throttle_limits_a_client(demo_limit_3):
    codes = [Client().get("/api/demo/scenario").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_spoofed_x_forwarded_for_does_not_bypass_the_throttle(demo_limit_3):
    """Regression (G6 F-01): DRF used to key throttles on any client-sent XFF header."""
    codes = [
        Client().get("/api/demo/scenario", HTTP_X_FORWARDED_FOR=f"10.0.0.{i}").status_code
        for i in range(5)
    ]
    assert codes.count(429) == 2


# --- Budget primitive -----------------------------------------------------------------------


def test_budget_is_all_or_nothing_across_windows_and_resets_per_window():
    now = [0.0]
    b = UsageBudget("t", {60: 10, 86_400: 15}, clock=lambda: now[0])
    assert b.try_reserve(8) and not b.try_reserve(3)  # minute window would overflow
    assert b.used(60) == 8 and b.used(86_400) == 8  # refused reservation spent nothing
    now[0] = 61.0
    assert b.try_reserve(7) and not b.try_reserve(1)  # day window now full (15)
    now[0] = 86_401.0
    assert b.try_reserve(10)


def test_budget_reservations_are_thread_safe():
    b = UsageBudget("t", {86_400: 20})
    granted = []
    start = threading.Barrier(50)

    def worker():
        start.wait()
        granted.append(b.try_reserve(1))

    threads = [threading.Thread(target=worker) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert granted.count(True) == 20


# --- Budgets stop provider calls before they happen -------------------------------------------


@override_settings(
    ROUTEGUARD_BUDGETS={
        "tomtom_route": {86_400: 1},
        "tomtom_geocode": {86_400: 1},
        "openmeteo_locations": {86_400: 10_000},
    }
)
def test_routing_budget_exhaustion_is_reported_before_calling_tomtom(upstream):  # noqa: F811
    budget.reset_all()
    assert post_plan(plan_body()).status_code == 200
    calls = len(upstream["calls"])
    r = post_plan(plan_body())
    assert r.status_code == 503 and r.json()["code"] == "provider_budget_exhausted"
    assert "Demo scenario" in r.json()["message"]
    assert len(upstream["calls"]) == calls  # no new TomTom request


@override_settings(
    ROUTEGUARD_BUDGETS={
        "tomtom_route": {86_400: 10},
        "tomtom_geocode": {86_400: 10},
        "openmeteo_locations": {86_400: 5},
    }
)
def test_weather_budget_refuses_whole_corridor_without_any_request(monkeypatch):
    from routing.api import views

    budget.reset_all()
    calls = []
    monkeypatch.setattr(
        views, "get_weather_client", lambda: om_client(openmeteo_handler(calls=calls))
    )
    r = Client().post(
        "/api/weather/corridor",
        data=json.dumps({"routes": [{"coordinates": ROUTE}], "load_weight_lb": 20_000}),
        content_type="application/json",
    )
    assert r.status_code == 503 and "allowance" in r.json()["message"]
    assert calls == []


@override_settings(
    ROUTEGUARD_BUDGETS={
        "tomtom_route": {86_400: 10},
        "tomtom_geocode": {86_400: 10},
        "openmeteo_locations": {86_400: 1_000},
    }
)
def test_weather_budget_exhaustion_marks_plan_weather_unknown(upstream):  # noqa: F811
    budget.reset_all()
    assert budget.openmeteo_budget().try_reserve(1_000)
    body = post_plan(plan_body()).json()
    assert upstream["weather_calls"] == []
    assert body["weather_status"] == "unavailable"
    assert body["recommended_route_id"] is None
    assert any("allowance is used up" in w for w in body["warnings"])


def test_retries_spend_budget_too():
    budget.reset_all()
    attempts = []

    def flaky(request):
        attempts.append(request)
        return httpx.Response(500)

    from datetime import UTC, datetime

    om_client(flaky).fetch([(41.0, -87.0)], [datetime(2026, 12, 15, 14, tzinfo=UTC)])
    assert len(attempts) == 2 and budget.openmeteo_budget().used(86_400) == 2


# --- Request bounds -------------------------------------------------------------------------


def corridor_post(body: bytes, **meta):
    return Client().generic(
        "POST", "/api/weather/corridor", body, content_type="application/json", **meta
    )


def test_raw_route_over_5000_points_is_rejected_and_thinned_route_accepted(monkeypatch):
    """The browser thins plan geometry (~7,000 raw points for Chicago-Nashville) to <= 2,000
    points before requesting the corridor; raw geometry is refused before any upstream call."""
    from routing.api import views

    calls = []
    monkeypatch.setattr(
        views, "get_weather_client", lambda: om_client(openmeteo_handler(calls=calls))
    )
    raw = [[-87.65 + 0.87 * i / 6_999, 41.85 - 5.68 * i / 6_999] for i in range(7_000)]
    # Three raw routes exceed the 600 KB body limit (413); one raw route fails validation.
    three = {"routes": [{"coordinates": raw}] * 3, "load_weight_lb": 20_000}
    assert corridor_post(json.dumps(three).encode()).status_code == 413
    one = {"routes": [{"coordinates": raw}], "load_weight_lb": 20_000}
    r = corridor_post(json.dumps(one).encode())
    assert r.status_code == 400 and calls == []
    stride = -(-6_999 // 1_999)
    thinned = raw[:-1:stride] + [raw[-1]]
    assert len(thinned) <= 2_000 and thinned[0] == raw[0] and thinned[-1] == raw[-1]
    body = {"routes": [{"coordinates": thinned}] * 3, "load_weight_lb": 20_000}
    assert corridor_post(json.dumps(body).encode()).status_code == 200


@pytest.mark.parametrize("length", ["", "0", "5", "abc"])
def test_missing_or_wrong_content_length_is_a_client_error(length):
    body = json.dumps({"routes": [{"coordinates": ROUTE}], "load_weight_lb": 20_000}).encode()
    r = corridor_post(body, CONTENT_LENGTH=length)
    assert r.status_code == 400
