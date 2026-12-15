"""Risk thresholds, cargo escalation and combined checkpoint risk."""

from datetime import UTC, datetime

import pytest

from routing.domain.risk import (
    RiskLevel,
    assess_checkpoint,
    classify_rain,
    classify_snow,
    classify_wind,
    escalate_wind_for_cargo,
)
from routing.domain.weather import ForecastMatch

L, M, H, S, N = (
    RiskLevel.LOW,
    RiskLevel.MODERATE,
    RiskLevel.HIGH,
    RiskLevel.SEVERE,
    RiskLevel.NO_TRAVEL,
)


@pytest.mark.parametrize(
    ("mph", "level"),
    [
        (0, L),
        (24.99, L),
        (25, M),
        (34.99, M),
        (35, H),
        (44.99, H),
        (45, S),
        (54.99, S),
        (55, N),
        (90, N),
    ],
)
def test_wind_boundaries(mph, level):
    assert classify_wind(mph) is level


@pytest.mark.parametrize(
    ("inches", "level"),
    [
        (0, L),
        (0.099, L),
        (0.10, M),
        (0.249, M),
        (0.25, H),
        (0.499, H),
        (0.50, S),
        (1.00, S),
        (1.001, N),
    ],
)
def test_rain_boundaries(inches, level):
    assert classify_rain(inches) is level


@pytest.mark.parametrize(
    ("inches", "level"),
    [
        (0, L),
        (0.49, L),
        (0.50, M),
        (0.99, M),
        (1.00, H),
        (1.99, H),
        (2.00, S),
        (3.00, S),
        (3.001, N),
    ],
)
def test_snow_boundaries(inches, level):
    assert classify_snow(inches) is level


def test_thresholds_use_unrounded_values():
    # 24.996 would display as "25.0" but is still Low.
    assert classify_wind(24.996) is L
    assert classify_rain(0.0999999) is L


# --- D. cargo escalation --------------------------------------------------------------


@pytest.mark.parametrize(
    ("mph", "cargo", "expected", "escalated"),
    [
        (50, 30_000, S, False),  # exactly 30,000 does not trigger rule B
        (50, 30_000.01, N, True),
        (40, 40_000, H, False),  # exactly 40,000 does not trigger rule C
        (40, 40_001, S, True),
        (55, 0, N, False),  # rule A: base already No Travel
        (45, 45_000, N, True),
        (35, 45_000, S, True),
        (34.99, 45_000, M, False),  # rule C needs >= 35 mph
        (44.99, 35_000, H, False),  # rule B needs >= 45 mph
    ],
)
def test_cargo_rules(mph, cargo, expected, escalated):
    level, reason = escalate_wind_for_cargo(classify_wind(mph), mph, cargo)
    assert level is expected and (reason is not None) is escalated


def test_escalation_never_reduces_severity():
    for mph in [0, 20, 30, 35, 40, 45, 50, 55, 70]:
        for cargo in [0, 30_000, 30_001, 40_000, 40_001, 120_000]:
            base = classify_wind(mph)
            assert escalate_wind_for_cargo(base, mph, cargo)[0] >= base


def wx(wind=10.0, rain=0.0, snow=0.0):
    missing = tuple(n for n, v in (("wind", wind), ("rain", rain), ("snow", snow)) if v is None)
    return ForecastMatch(
        datetime(2026, 12, 16, tzinfo=UTC), wind, rain, snow, None, "exact", (), None, missing
    )


def test_cargo_rules_use_cargo_not_gross_weight():
    # 20,000 lb cargo (55,000 lb gross) must not trigger the > 30,000 / > 40,000 lb rules.
    r = assess_checkpoint(wx(wind=50), cargo_lb=20_000)
    assert r.wind is S and not r.cargo_escalated
    assert assess_checkpoint(wx(wind=50), cargo_lb=31_000).wind is N


def test_escalation_reason_is_explained_and_only_applies_to_wind():
    r = assess_checkpoint(wx(wind=40, rain=0.3, snow=1.5), cargo_lb=45_000)
    assert r.wind_base is H and r.wind is S and r.cargo_escalated
    assert "45,000" not in r.escalation_reason and "40,000 lb" in r.escalation_reason
    assert r.rain is H and r.snow is H  # cargo does not escalate rain or snow


# --- E. combined risk ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "combined", "dominant"),
    [
        ({"wind": 40}, H, ("wind",)),
        ({"rain": 0.6}, S, ("rain",)),
        ({"snow": 3.5}, N, ("snow",)),
        ({"wind": 30, "rain": 0.2}, M, ("wind", "rain")),
        ({"wind": 46, "rain": 0.7, "snow": 2.5}, S, ("wind", "rain", "snow")),
        ({}, L, ("wind", "rain", "snow")),
    ],
)
def test_combined_is_max_with_every_dominant_hazard(kwargs, combined, dominant):
    r = assess_checkpoint(wx(**kwargs), cargo_lb=0)
    assert r.complete and r.combined is combined and r.dominant_hazards == dominant


def test_missing_variable_makes_combined_unknown_not_low():
    r = assess_checkpoint(wx(rain=None), cargo_lb=0)
    assert not r.complete and r.combined is None
    assert r.worst_known is L  # known lower bound retained, but never presented as Low


def test_known_no_travel_is_preserved_when_other_fields_are_missing():
    r = assess_checkpoint(wx(wind=60, rain=None, snow=None), cargo_lb=0)
    assert r.combined is N and not r.complete and r.dominant_hazards == ("wind",)


def test_known_severe_with_missing_data_stays_unknown():
    r = assess_checkpoint(wx(wind=50, snow=None), cargo_lb=0)
    assert r.combined is None and r.worst_known is S


def test_all_missing():
    r = assess_checkpoint(wx(wind=None, rain=None, snow=None), cargo_lb=0)
    assert r.combined is None and r.worst_known is None and r.dominant_hazards == ()
