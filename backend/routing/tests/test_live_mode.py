"""G7: with live providers switched off, nothing can reach TomTom or Open-Meteo."""

from datetime import timedelta

import httpx
import pytest
from django.test import Client, override_settings

from routing.services.openmeteo import OpenMeteoClient
from routing.services.tomtom import ProviderError, TomTomClient
from routing.tests.test_api_trips import plan_body, post_plan, upstream  # noqa: F401
from routing.tests.test_corridor_weather import NOW, ROUTE

live_off = override_settings(ROUTEGUARD_LIVE_PROVIDERS=False)


@pytest.fixture
def network(monkeypatch):
    """Records (and blocks) every real outbound HTTP send, whatever the transport."""
    sent = []

    def refuse(self, request, **kwargs):
        sent.append(str(request.url.host))
        raise AssertionError("outbound request attempted")

    monkeypatch.setattr(httpx.Client, "send", refuse)
    return sent


@live_off
def test_capabilities_reports_live_planning_off():
    assert Client().get("/api/capabilities").json() == {"live_planning": False}


def test_capabilities_reports_live_planning_on_by_default():
    assert Client().get("/api/capabilities").json() == {"live_planning": True}


@live_off
@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.get("/api/geocode", {"q": "Chicago, IL"}),
        lambda c: post_plan(plan_body()),
        lambda c: c.post(
            "/api/weather/corridor",
            {"routes": [{"coordinates": ROUTE}], "load_weight_lb": 20_000},
            content_type="application/json",
        ),
    ],
    ids=["geocode", "plan", "corridor"],
)
def test_live_endpoints_fail_closed_without_any_upstream_request(network, call):
    response = call(Client())
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "live_disabled"
    assert "Demo scenario" in body["message"]
    assert network == []


@live_off
def test_live_endpoints_stay_closed_under_repeated_requests(network):
    # Refusal happens before throttling and is not a budget: it never opens up.
    for _ in range(15):
        assert Client().get("/api/geocode", {"q": "Chicago"}).status_code == 503
    assert network == []


@live_off
def test_tomtom_client_refuses_even_if_called_directly(network):
    client = TomTomClient(api_key="test-key-not-real")
    with pytest.raises(ProviderError) as exc:
        client.geocode("Chicago", limit=5)
    assert exc.value.code == "live_disabled"
    assert network == []


@live_off
def test_openmeteo_client_refuses_even_if_called_directly(network):
    client = OpenMeteoClient(now=lambda: NOW, sleep=lambda s: None)
    result = client.fetch([(41.8, -87.6)], [NOW + timedelta(hours=2)])
    assert result.failed_locations == 1 and "live_disabled" in result.errors
    assert network == []


@live_off
@pytest.mark.parametrize("path", ["/api/health", "/api/demo/scenario", "/api/demo/corridor"])
def test_demo_and_health_still_work_with_live_off(network, path):
    assert Client().get(path).status_code == 200
    assert network == []
