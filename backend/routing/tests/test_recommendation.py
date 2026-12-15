"""Exposure aggregation, eligibility and lexicographic recommendation."""

import pytest

from routing.domain.recommendation import (
    Ineligibility,
    RouteFacts,
    aggregate_exposure,
    eligibility,
    recommend,
)
from routing.domain.risk import CheckpointRisk, RiskLevel

MILE = 1609.344
L, M, H, S, N = (
    RiskLevel.LOW,
    RiskLevel.MODERATE,
    RiskLevel.HIGH,
    RiskLevel.SEVERE,
    RiskLevel.NO_TRAVEL,
)
UNKNOWN = object()
# 115 mi at 25 mi: midpoint attribution 12.5, 25, 25, 25, 20, 7.5 mi (G2).
ATTR_115 = [x * MILE for x in (12.5, 25, 25, 25, 20, 7.5)]


def risk(level, *, complete=True):
    if level is UNKNOWN:
        return CheckpointRisk(None, None, None, None, False, None, False, None, None, ())
    combined = level if complete or level is N else None
    return CheckpointRisk(level, level, L, L, False, None, complete, combined, level, ("wind",))


def exposure(levels, attributed=ATTR_115):
    return aggregate_exposure([risk(x) for x in levels], attributed)


def miles(e, cat):
    return e.distance_m[cat] / MILE


# --- F. aggregation ------------------------------------------------------------------


def test_uniform_route():
    e = exposure([M] * 6)
    assert miles(e, "moderate") == pytest.approx(115) and e.average_risk == pytest.approx(1.0)
    assert all(e.distance_m[c] == 0.0 for c in ("low", "high", "severe", "no_travel", "unknown"))
    assert e.coverage == 1.0 and e.worst_known is M


def test_mixed_route_with_final_partial_attribution():
    e = exposure([L, L, M, H, S, L])
    assert miles(e, "low") == pytest.approx(12.5 + 25 + 7.5)
    assert miles(e, "moderate") == pytest.approx(25)
    assert miles(e, "high") == pytest.approx(25)
    assert miles(e, "severe") == pytest.approx(20)  # final interval is partial
    assert e.average_risk == pytest.approx((25 * 1 + 25 * 2 + 20 * 3) / 115)
    assert e.worst_known is S and e.checkpoint_counts["low"] == 3


def test_distance_is_conserved_and_never_double_counted():
    for levels in ([L] * 6, [L, M, H, S, N, UNKNOWN], [UNKNOWN] * 6, [N, N, L, L, L, L]):
        e = exposure(levels)
        assert sum(e.distance_m.values()) == pytest.approx(e.total_m, abs=1e-6)
        assert sum(e.checkpoint_counts.values()) == 6


def test_unknown_weather_has_no_average_and_reports_coverage():
    e = exposure([L, L, UNKNOWN, L, L, L])
    assert e.average_risk is None and miles(e, "unknown") == pytest.approx(25)
    assert e.coverage == pytest.approx(90 / 115) and miles(e, "low") == pytest.approx(90)


def test_known_no_travel_with_incomplete_data_counts_once_as_no_travel():
    levels = [risk(L), risk(N, complete=False), risk(L), risk(L), risk(L), risk(L)]
    e = aggregate_exposure(levels, ATTR_115)
    assert miles(e, "no_travel") == pytest.approx(25) and e.distance_m["unknown"] == 0.0
    assert e.incomplete_m / MILE == pytest.approx(25) and e.average_risk is None


def test_near_zero_residue_is_not_reported_as_exposure():
    e = aggregate_exposure([risk(L), risk(H)], [100.0, 1e-9])
    assert e.distance_m["high"] == 0.0


# --- G. eligibility ------------------------------------------------------------------


def facts(route_id="route-1", *, levels=(L,) * 6, idx=0, duration=3600.0, **kw):
    base = dict(truck_compatibility="compatible", overweight=False, provider_timing=True)
    base.update(kw)
    return RouteFacts(
        route_id, f"Route {route_id[-1]}", idx, duration, exposure=exposure(levels), **base
    )


def test_fully_eligible():
    assert eligibility(facts()) == []


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"truck_compatibility": "incompatible_sections"}, Ineligibility.UNSUPPORTED_TRAVEL_MODE),
        ({"truck_compatibility": "unknown"}, Ineligibility.TRUCK_COMPATIBILITY_UNKNOWN),
        ({"overweight": True}, Ineligibility.REFERENCE_VEHICLE_OVERWEIGHT),
        ({"provider_timing": False}, Ineligibility.APPROXIMATE_ETA),
        ({"levels": (L, UNKNOWN, L, L, L, L)}, Ineligibility.INCOMPLETE_WEATHER),
        ({"levels": (L, N, L, L, L, L)}, Ineligibility.NO_TRAVEL_WEATHER),
    ],
)
def test_each_exclusion_reason(kw, reason):
    assert eligibility(facts(**kw)) == [reason]


def test_multiple_reasons_are_all_returned():
    r = eligibility(facts(overweight=True, provider_timing=False, levels=(N, UNKNOWN, L, L, L, L)))
    assert set(r) == {
        Ineligibility.REFERENCE_VEHICLE_OVERWEIGHT,
        Ineligibility.APPROXIMATE_ETA,
        Ineligibility.INCOMPLETE_WEATHER,
        Ineligibility.NO_TRAVEL_WEATHER,
    }


def test_severe_route_can_still_be_eligible():
    assert eligibility(facts(levels=(S,) * 6)) == []


# --- H. recommendation ---------------------------------------------------------------


def test_fewer_severe_miles_wins_even_if_slower():
    a = facts("route-1", levels=(L, S, L, L, L, L), duration=1000)  # 25 Severe mi, fastest
    b = facts("route-2", levels=(L, H, H, H, S, L), idx=1, duration=9000)  # 20 Severe mi
    rec = recommend([a, b])
    assert rec.route_id == "route-2" and rec.ranking == ["route-2", "route-1"]
    assert "fewer Severe-risk miles" in rec.explanation and "20.0 vs 25.0" in rec.explanation


def test_high_miles_break_severe_tie():
    a = facts("route-1", levels=(L, H, H, L, L, L))
    b = facts("route-2", levels=(L, H, L, L, L, L), idx=1, duration=9999)
    rec = recommend([a, b])
    assert rec.route_id == "route-2" and "fewer High-risk miles" in rec.explanation


def test_average_risk_breaks_exposure_tie():
    a = facts("route-1", levels=(M, M, L, L, L, L))
    b = facts("route-2", levels=(L, M, L, L, L, L), idx=1, duration=9999)
    rec = recommend([a, b])
    assert rec.route_id == "route-2" and "average risk is lower" in rec.explanation


def test_explanation_names_why_the_fastest_route_lost():
    a = facts("route-1", levels=(L,) * 6, duration=5000)
    b = facts("route-2", levels=(L,) * 6, idx=1, duration=6000)
    c = facts("route-3", levels=(L, H, L, L, L, L), idx=2, duration=1000)
    rec = recommend([a, b, c])
    assert (
        rec.route_id == "route-1"
        and "Route 3 is faster but has more High-risk miles" in rec.explanation
    )


def test_duration_breaks_risk_tie():
    a = facts("route-1", duration=5000)
    b = facts("route-2", idx=1, duration=4000)
    rec = recommend([a, b])
    assert rec.route_id == "route-2" and "shorter travel time" in rec.explanation


def test_exact_tie_uses_provider_order_deterministically():
    a, b = facts("route-1", idx=0), facts("route-2", idx=1)
    assert recommend([b, a]).route_id == "route-1" and recommend([a, b]).route_id == "route-1"
    assert "route order" in recommend([a, b]).explanation


def test_ineligible_route_is_excluded_even_if_best():
    a = facts("route-1", levels=(L,) * 6, provider_timing=False)
    b = facts("route-2", levels=(S,) * 6, idx=1)
    rec = recommend([a, b])
    assert rec.route_id == "route-2" and rec.ineligible == {
        "route-1": [Ineligibility.APPROXIMATE_ETA]
    }
    assert "only route" in rec.explanation


def test_all_routes_ineligible_gives_no_recommendation():
    a = facts("route-1", levels=(L, N, L, L, L, L))  # least dangerous No Travel route
    b = facts("route-2", levels=(N,) * 6, idx=1)
    rec = recommend([a, b])
    assert rec.route_id is None and rec.status == "none_eligible" and rec.ranking == []
    assert "no travel weather" in rec.explanation.lower()


def test_ranking_is_lexicographic_not_weighted():
    # route-1: 0 Severe / 95 High mi; route-2: 7.5 Severe / 0 High mi. Any additive score
    # (e.g. 3*severe + 2*high) prefers route-2; the assessment priority prefers zero Severe.
    a = facts("route-1", levels=(L, H, H, H, H, L))
    b = facts("route-2", levels=(L, L, L, L, L, S), idx=1)
    assert recommend([a, b]).route_id == "route-1"
