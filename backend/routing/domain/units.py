"""Exact unit conversions and the approved reference vehicle (docs/decisions.md D-3)."""

from dataclasses import dataclass

KG_PER_LB = 0.45359237  # exact, by definition
METERS_PER_MILE = 1609.344  # exact, by definition


def lb_to_kg(pounds: float) -> float:
    return pounds * KG_PER_LB


def meters_to_miles(meters: float) -> float:
    return meters / METERS_PER_MILE


@dataclass(frozen=True)
class ReferenceVehicle:
    """Explicit reference-vehicle assumptions, not universal specifications."""

    empty_weight_lb: int = 35_000
    gross_weight_limit_lb: int = 80_000
    axles: int = 5
    trailers: int = 1  # TomTom v1 has no trailer-count parameter; kept for disclosure only.

    def combined_weight_lb(self, cargo_lb: float) -> float:
        return self.empty_weight_lb + cargo_lb

    def combined_weight_kg(self, cargo_lb: float) -> int:
        """TomTom `vehicleWeight` is an integer in kilograms."""
        return round(lb_to_kg(self.combined_weight_lb(cargo_lb)))

    def exceeds_gross_limit(self, cargo_lb: float) -> bool:
        """Flag (never clamp) loads beyond the reference vehicle's legal gross weight."""
        return self.combined_weight_lb(cargo_lb) > self.gross_weight_limit_lb


REFERENCE_VEHICLE = ReferenceVehicle()
