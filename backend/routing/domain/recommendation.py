"""Route exposure aggregation, eligibility and lexicographic recommendation (pure).

Ranking key for eligible routes, ascending (assessment order, no weighted scoring):
    (severe_m, high_m, average_risk, duration_s, provider_index)
provider_index is a deterministic tie-breaker only for exact ties.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from routing.domain.risk import CheckpointRisk, RiskLevel
from routing.domain.units import METERS_PER_MILE

UNKNOWN = "unknown"
CATEGORIES = (*(lvl.label for lvl in RiskLevel), UNKNOWN)
ZERO_TOLERANCE_M = 1e-6  # float residue below this is reported as exactly zero


class Ineligibility(StrEnum):
    TRUCK_COMPATIBILITY_UNKNOWN = "TRUCK_COMPATIBILITY_UNKNOWN"
    UNSUPPORTED_TRAVEL_MODE = "UNSUPPORTED_TRAVEL_MODE"
    REFERENCE_VEHICLE_OVERWEIGHT = "REFERENCE_VEHICLE_OVERWEIGHT"
    APPROXIMATE_ETA = "APPROXIMATE_ETA"
    INCOMPLETE_WEATHER = "INCOMPLETE_WEATHER"
    NO_TRAVEL_WEATHER = "NO_TRAVEL_WEATHER"


INELIGIBILITY_TEXT = {
    Ineligibility.TRUCK_COMPATIBILITY_UNKNOWN: "Truck compatibility could not be confirmed",
    Ineligibility.UNSUPPORTED_TRAVEL_MODE: "Part of the route is not truck-routable",
    Ineligibility.REFERENCE_VEHICLE_OVERWEIGHT: "Load exceeds the reference vehicle capacity",
    Ineligibility.APPROXIMATE_ETA: "Checkpoint times are approximate",
    Ineligibility.INCOMPLETE_WEATHER: "Weather data is incomplete",
    Ineligibility.NO_TRAVEL_WEATHER: "No Travel weather conditions",
}


@dataclass(frozen=True)
class RouteExposure:
    total_m: float
    distance_m: dict[str, float]  # one category per checkpoint; sums to total_m
    incomplete_m: float  # distance whose weather is incomplete (incl. known No Travel)
    coverage: float  # complete-weather distance / total, 0..1
    worst_known: RiskLevel | None
    average_risk: float | None  # only when coverage is complete
    checkpoint_counts: dict[str, int]
    hazard_checkpoints: dict[str, int]  # checkpoints where a hazard is dominant at >= High


def aggregate_exposure(
    risks: Sequence[CheckpointRisk], attributed_m: Sequence[float]
) -> RouteExposure:
    if len(risks) != len(attributed_m) or not risks:
        raise ValueError("Each checkpoint needs exactly one attributed distance.")
    distance = dict.fromkeys(CATEGORIES, 0.0)
    counts = dict.fromkeys(CATEGORIES, 0)
    hazards = {"wind": 0, "rain": 0, "snow": 0}
    incomplete = 0.0
    weighted = 0.0
    worst: RiskLevel | None = None
    for risk, d in zip(risks, attributed_m, strict=True):
        category = risk.combined.label if risk.combined is not None else UNKNOWN
        distance[category] += d
        counts[category] += 1
        if not risk.complete:
            incomplete += d
        if risk.worst_known is not None:
            worst = risk.worst_known if worst is None else max(worst, risk.worst_known)
            if risk.worst_known >= RiskLevel.HIGH:
                for h in risk.dominant_hazards:
                    hazards[h] += 1
        if risk.combined is not None:
            weighted += int(risk.combined) * d
    total = sum(attributed_m)
    distance = {k: (0.0 if abs(v) < ZERO_TOLERANCE_M else v) for k, v in distance.items()}
    complete = incomplete < ZERO_TOLERANCE_M
    return RouteExposure(
        total_m=total,
        distance_m=distance,
        incomplete_m=0.0 if complete else incomplete,
        coverage=1.0 if complete else max(0.0, (total - incomplete) / total),
        worst_known=worst,
        average_risk=weighted / total if complete else None,
        checkpoint_counts=counts,
        hazard_checkpoints=hazards,
    )


@dataclass(frozen=True)
class RouteFacts:
    route_id: str
    name: str
    provider_index: int
    duration_s: float
    truck_compatibility: str  # compatible | incompatible_sections | unknown
    overweight: bool
    provider_timing: bool
    exposure: RouteExposure


def eligibility(route: RouteFacts) -> list[Ineligibility]:
    reasons = []
    if route.truck_compatibility == "unknown":
        reasons.append(Ineligibility.TRUCK_COMPATIBILITY_UNKNOWN)
    if route.truck_compatibility == "incompatible_sections":
        reasons.append(Ineligibility.UNSUPPORTED_TRAVEL_MODE)
    if route.overweight:
        reasons.append(Ineligibility.REFERENCE_VEHICLE_OVERWEIGHT)
    if not route.provider_timing:
        reasons.append(Ineligibility.APPROXIMATE_ETA)
    if route.exposure.incomplete_m > 0:
        reasons.append(Ineligibility.INCOMPLETE_WEATHER)
    if route.exposure.distance_m[RiskLevel.NO_TRAVEL.label] > 0:
        reasons.append(Ineligibility.NO_TRAVEL_WEATHER)
    return reasons


def ranking_key(route: RouteFacts) -> tuple:
    e = route.exposure
    assert e.average_risk is not None, "only fully analysed routes are ranked"
    return (
        e.distance_m[RiskLevel.SEVERE.label],
        e.distance_m[RiskLevel.HIGH.label],
        e.average_risk,
        route.duration_s,
        route.provider_index,
    )


@dataclass(frozen=True)
class Recommendation:
    status: str  # recommended | none_eligible
    route_id: str | None
    ranking: list[str]  # eligible route IDs, best first
    explanation: str
    ineligible: dict[str, list[Ineligibility]] = field(default_factory=dict)


def _mi(meters: float) -> str:
    return f"{meters / METERS_PER_MILE:.1f}"


_CRITERIA = ("Severe-risk miles", "High-risk miles", "average risk", "travel time")


def _decisive(best: RouteFacts, other: RouteFacts) -> int:
    kb, ko = ranking_key(best), ranking_key(other)
    return next((i for i in range(4) if kb[i] != ko[i]), 4)


def _explain(best: RouteFacts, runner: RouteFacts) -> str:
    kb, kr = ranking_key(best), ranking_key(runner)
    if kb[0] != kr[0]:
        return (
            f"{best.name} is recommended because it has fewer Severe-risk miles "
            f"({_mi(kb[0])} vs {_mi(kr[0])}) than {runner.name}."
        )
    if kb[1] != kr[1]:
        return (
            f"{best.name} is recommended: Severe-risk miles are tied ({_mi(kb[0])}), and it has "
            f"fewer High-risk miles ({_mi(kb[1])} vs {_mi(kr[1])}) than {runner.name}."
        )
    if kb[2] != kr[2]:
        return (
            f"{best.name} is recommended: Severe and High miles are tied, and its "
            f"distance-weighted average risk is lower ({kb[2]:.3f} vs {kr[2]:.3f}) "
            f"than {runner.name}'s."
        )
    if kb[3] != kr[3]:
        return (
            f"{best.name} is recommended: weather exposure is tied with {runner.name}, "
            f"so the shorter travel time decides ({kb[3] / 3600:.2f} h vs {kr[3] / 3600:.2f} h)."
        )
    return (
        f"{best.name} is recommended: it is identical on every criterion to {runner.name}, "
        "so the provider's route order breaks the tie."
    )


def recommend(routes: Sequence[RouteFacts]) -> Recommendation:
    ineligible = {r.route_id: eligibility(r) for r in routes}
    eligible = [r for r in routes if not ineligible[r.route_id]]
    ineligible = {k: v for k, v in ineligible.items() if v}
    if not eligible:
        reasons = sorted({reason for rs in ineligible.values() for reason in rs})
        text = "; ".join(INELIGIBILITY_TEXT[r].lower() for r in reasons)
        return Recommendation(
            status="none_eligible",
            route_id=None,
            ranking=[],
            explanation=f"No route can be recommended: {text}."
            if text
            else "No routes to compare.",
            ineligible=ineligible,
        )
    ranked = sorted(eligible, key=ranking_key)
    best = ranked[0]
    if len(ranked) == 1:
        others = len(routes) - 1
        explanation = f"{best.name} is the only route that meets every eligibility condition" + (
            f"; the other {others} route(s) were excluded." if others else "."
        )
    else:
        explanation = _explain(best, ranked[1])
        fastest = min(ranked, key=lambda r: (r.duration_s, r.provider_index))
        if fastest is not best and fastest is not ranked[1]:
            explanation += (
                f" {fastest.name} is faster but has more {_CRITERIA[_decisive(best, fastest)]}."
            )
        elif fastest is ranked[1] and _decisive(best, fastest) < 3:
            explanation += f" {fastest.name} is faster but ranks lower on weather exposure."
    return Recommendation(
        status="recommended",
        route_id=best.route_id,
        ranking=[r.route_id for r in ranked],
        explanation=explanation,
        ineligible=ineligible,
    )
