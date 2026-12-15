"""Weather risk classification, cargo escalation and combined checkpoint risk (pure).

Thresholds are the assessment's, compared exactly on unrounded normalized values with
no epsilon. Wind bands are [lower, upper); rain and snow "Severe" bands include their
upper bound (<= 1.00 in/h, <= 3.0 in/h), and "No Travel" is strictly above it.
"""

from dataclasses import dataclass
from enum import IntEnum

from routing.domain.weather import ForecastMatch


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.lower()


CARGO_NO_TRAVEL_LB = 30_000  # with wind >= 45 and < 55 mph
CARGO_SEVERE_LB = 40_000  # with wind >= 35 and < 45 mph


def classify_wind(mph: float) -> RiskLevel:
    if mph < 25:
        return RiskLevel.LOW
    if mph < 35:
        return RiskLevel.MODERATE
    if mph < 45:
        return RiskLevel.HIGH
    if mph < 55:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def classify_rain(inches_per_hour: float) -> RiskLevel:
    if inches_per_hour < 0.10:
        return RiskLevel.LOW
    if inches_per_hour < 0.25:
        return RiskLevel.MODERATE
    if inches_per_hour < 0.50:
        return RiskLevel.HIGH
    if inches_per_hour <= 1.00:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def classify_snow(inches_per_hour: float) -> RiskLevel:
    if inches_per_hour < 0.5:
        return RiskLevel.LOW
    if inches_per_hour < 1.0:
        return RiskLevel.MODERATE
    if inches_per_hour < 2.0:
        return RiskLevel.HIGH
    if inches_per_hour <= 3.0:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def escalate_wind_for_cargo(
    base: RiskLevel, wind_mph: float, cargo_lb: float
) -> tuple[RiskLevel, str | None]:
    """Apply cargo rules to wind only, using the user-entered cargo weight (not gross).

    Returns (adjusted level, explanation or None). Escalation never lowers a level.
    """
    if wind_mph >= 55:
        return RiskLevel.NO_TRAVEL, None  # base rule already No Travel for any load
    if 45 <= wind_mph < 55 and cargo_lb > CARGO_NO_TRAVEL_LB:
        return max(base, RiskLevel.NO_TRAVEL), (
            f"Wind {wind_mph:.1f} mph with cargo over {CARGO_NO_TRAVEL_LB:,} lb: No Travel"
        )
    if 35 <= wind_mph < 45 and cargo_lb > CARGO_SEVERE_LB:
        return max(base, RiskLevel.SEVERE), (
            f"Wind {wind_mph:.1f} mph with cargo over {CARGO_SEVERE_LB:,} lb: Severe"
        )
    return base, None


@dataclass(frozen=True)
class CheckpointRisk:
    wind_base: RiskLevel | None
    wind: RiskLevel | None  # after cargo escalation
    rain: RiskLevel | None
    snow: RiskLevel | None
    cargo_escalated: bool
    escalation_reason: str | None
    complete: bool  # all three hazards known
    combined: RiskLevel | None  # None = Unknown (incomplete and not provably No Travel)
    worst_known: RiskLevel | None  # max over known hazards (lower bound when incomplete)
    dominant_hazards: tuple[str, ...]  # hazards at the combined/worst-known level


def assess_checkpoint(match: ForecastMatch, cargo_lb: float) -> CheckpointRisk:
    wind_base = classify_wind(match.wind_mph) if match.wind_mph is not None else None
    wind, reason = (None, None)
    if wind_base is not None and match.wind_mph is not None:
        wind, reason = escalate_wind_for_cargo(wind_base, match.wind_mph, cargo_lb)
    rain = classify_rain(match.rain_in_per_hour) if match.rain_in_per_hour is not None else None
    snow = classify_snow(match.snow_in_per_hour) if match.snow_in_per_hour is not None else None

    known = {
        name: lvl
        for name, lvl in (("wind", wind), ("rain", rain), ("snow", snow))
        if lvl is not None
    }
    complete = len(known) == 3
    worst = max(known.values()) if known else None
    dominant = (
        tuple(name for name, lvl in known.items() if lvl == worst) if worst is not None else ()
    )

    if complete:
        combined = worst
    elif worst is RiskLevel.NO_TRAVEL:
        combined = RiskLevel.NO_TRAVEL  # a known No Travel hazard stands despite gaps
    else:
        combined = None  # Unknown: never presented as Low
    return CheckpointRisk(
        wind_base=wind_base,
        wind=wind,
        rain=rain,
        snow=snow,
        cargo_escalated=reason is not None,
        escalation_reason=reason,
        complete=complete,
        combined=combined,
        worst_known=worst,
        dominant_hazards=dominant,
    )
