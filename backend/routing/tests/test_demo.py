"""Demonstration scenarios run through the real engine and are always labelled."""

import pytest
from django.test import Client

from routing import demo

MILE = 1609.344


def get(name):
    return Client().get("/api/demo/scenario", {"name": name})


def test_mixed_risk_scenario_uses_real_ranking_and_escalation():
    body = get("mixed-risk").json()
    assert body["mode"] == "demo" and body["demo"]["label"] == "Simulated Data — Demonstration Only"
    assert body["weather"]["http_requests"] == 0 and body["weather"]["provider_url"] is None
    a, b, c = body["routes"]
    assert body["recommended_route_id"] == a["route_id"]
    assert b["duration_s"] < a["duration_s"] and b["duration_s"] < c["duration_s"]  # B fastest
    assert a["risk_summary"]["distance_m"]["severe"] == 0
    assert a["risk_summary"]["distance_m"]["no_travel"] == 0
    assert b["risk_summary"]["distance_m"]["severe"] > 0 and b["eligibility"]["eligible"]
    assert b["eligibility"]["rank"] == 2
    codes = {r["code"] for r in c["eligibility"]["reasons"]}
    assert codes == {"NO_TRAVEL_WEATHER", "INCOMPLETE_WEATHER"}
    escalated = [cp for cp in c["checkpoints"] if cp["risk"]["cargo_escalated"]]
    assert escalated and all(cp["risk"]["wind_base"] == "severe" for cp in escalated)
    assert all(cp["risk"]["combined"] == "no_travel" for cp in escalated)
    assert "fewer Severe-risk miles" in body["recommendation"]["explanation"]
    # Every level appears somewhere, and distances are conserved.
    seen = {cp["risk"]["combined"] for r in body["routes"] for cp in r["checkpoints"]}
    assert seen == {"low", "moderate", "high", "severe", "no_travel", "unknown"}
    for r in body["routes"]:
        assert sum(r["risk_summary"]["distance_m"].values()) == pytest.approx(
            r["distance_m"], abs=1
        )


def test_no_eligible_route_scenario():
    body = get("no-eligible-route").json()
    assert body["recommended_route_id"] is None
    assert body["recommendation"]["status"] == "none_eligible"
    assert all(not r["eligibility"]["eligible"] for r in body["routes"])


def test_unknown_scenario_is_rejected():
    response = get("anything")
    assert response.status_code == 400 and response.json()["code"] == "validation_error"


def test_demo_makes_no_provider_calls(monkeypatch):
    from routing.api import views

    monkeypatch.setattr(views, "get_tomtom_client", lambda: pytest.fail("TomTom used"))
    monkeypatch.setattr(views, "get_weather_client", lambda: pytest.fail("Open-Meteo used"))
    assert get("mixed-risk").status_code == 200


def test_zone_lookup_defaults_to_calm():
    assert demo.weather_at((), 0, 0) == demo.CALM
