"""Request validation and response shaping. Limits are documented in docs/architecture.md §4."""

import math
from datetime import UTC, datetime, timedelta

from rest_framework import serializers

from routing.domain.checkpoints import SUPPORTED_INTERVALS_MILES
from routing.domain.departure import DepartureTimeError, local_departure_to_utc
from routing.domain.geo import haversine_m
from routing.domain.models import LatLon
from routing.domain.units import METERS_PER_MILE, REFERENCE_VEHICLE
from routing.services.trip_planner import REQUESTED_ROUTE_COUNT, PlanRequest, TripPlan

GEOCODE_MIN_CHARS = 2
GEOCODE_MAX_CHARS = 120
GEOCODE_MAX_RESULTS = 5
MAX_LOAD_WEIGHT_LB = 200_000  # sanity bound only; overweight loads are flagged, not clamped
MIN_TRIP_SEPARATION_M = 500
MAX_STRAIGHT_LINE_MILES = 4_000  # covers any US pair reachable by road, incl. Alaska
MAX_DEPARTURE_AHEAD = timedelta(days=14)
DEPARTURE_PAST_GRACE = timedelta(minutes=5)


class GeocodeQuerySerializer(serializers.Serializer):
    q = serializers.CharField(
        min_length=GEOCODE_MIN_CHARS, max_length=GEOCODE_MAX_CHARS, trim_whitespace=True
    )

    def validate_q(self, value: str) -> str:
        if any(ord(c) < 32 for c in value):
            raise serializers.ValidationError("Query contains control characters.")
        return value


class LocationSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=200, trim_whitespace=True)
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)

    def validate(self, attrs):
        if not (math.isfinite(attrs["latitude"]) and math.isfinite(attrs["longitude"])):
            raise serializers.ValidationError("Coordinates must be finite numbers.")
        return attrs


class PlanRequestSerializer(serializers.Serializer):
    origin = LocationSerializer()
    destination = LocationSerializer()
    departure_local = serializers.DateTimeField(
        input_formats=["%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"]
    )
    departure_timezone = serializers.CharField(max_length=64)
    load_weight_lb = serializers.FloatField(min_value=0, max_value=MAX_LOAD_WEIGHT_LB)
    checkpoint_interval_miles = serializers.ChoiceField(choices=SUPPORTED_INTERVALS_MILES)

    def to_internal_value(self, data):
        # DRF's DateTimeField would attach the server zone (UTC); keep the wall time naive.
        values = super().to_internal_value(data)
        values["departure_local"] = values["departure_local"].replace(tzinfo=None)
        return values

    def validate_load_weight_lb(self, value: float) -> float:
        if not math.isfinite(value):
            raise serializers.ValidationError("Load weight must be a finite number.")
        return value

    def validate(self, attrs):
        try:
            departure_utc = local_departure_to_utc(
                attrs["departure_local"], attrs["departure_timezone"]
            )
        except DepartureTimeError as exc:
            field = "departure_timezone" if exc.code == "invalid_timezone" else "departure_local"
            raise serializers.ValidationError({field: [str(exc)]}, code=exc.code) from exc

        now = datetime.now(UTC)
        if departure_utc < now - DEPARTURE_PAST_GRACE:
            raise serializers.ValidationError({"departure_local": ["Departure is in the past."]})
        if departure_utc > now + MAX_DEPARTURE_AHEAD:
            raise serializers.ValidationError(
                {"departure_local": ["Departure must be within 14 days (forecast horizon)."]}
            )

        origin = LatLon(attrs["origin"]["latitude"], attrs["origin"]["longitude"])
        destination = LatLon(attrs["destination"]["latitude"], attrs["destination"]["longitude"])
        separation = haversine_m(origin, destination)
        if separation < MIN_TRIP_SEPARATION_M:
            raise serializers.ValidationError(
                {"destination": ["Destination must differ from the origin."]}
            )
        if separation > MAX_STRAIGHT_LINE_MILES * METERS_PER_MILE:
            raise serializers.ValidationError(
                {"destination": ["Locations are too far apart for a single truck trip."]}
            )
        attrs["departure_utc"] = departure_utc
        return attrs

    def to_plan_request(self) -> PlanRequest:
        d = self.validated_data
        return PlanRequest(
            origin=LatLon(d["origin"]["latitude"], d["origin"]["longitude"]),
            origin_label=d["origin"]["label"],
            destination=LatLon(d["destination"]["latitude"], d["destination"]["longitude"]),
            destination_label=d["destination"]["label"],
            departure_at_utc=d["departure_utc"],
            departure_timezone=d["departure_timezone"],
            load_weight_lb=d["load_weight_lb"],
            interval_miles=d["checkpoint_interval_miles"],
        )


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def serialize_plan(plan: TripPlan) -> dict:
    req = plan.request
    routes = []
    for planned in plan.routes:
        r, cps = planned.route, planned.checkpoints
        routes.append(
            {
                "route_id": r.route_id,
                "provider_index": r.provider_index,
                "name": f"Route {chr(ord('A') + len(routes))}",
                "distance_m": r.length_m,
                "duration_s": r.travel_time_s,
                "no_traffic_duration_s": r.no_traffic_travel_time_s,
                "traffic_delay_s": r.traffic_delay_s,
                "departure_at": _iso(r.departure_at),
                "arrival_at": _iso(r.arrival_at),
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(p.lon, 6), round(p.lat, 6)] for p in r.points],
                },
                "timing_source": r.timing_source.value,
                "timing_breakpoint_count": len(r.breakpoints),
                "truck_compatibility": r.truck_compatibility.value,
                "unsupported_sections": [
                    {
                        "travel_mode": s.travel_mode,
                        "start_distance_m": s.start_distance_m,
                        "end_distance_m": s.end_distance_m,
                    }
                    for s in r.unsupported_sections
                ],
                "warnings": list(r.warnings),
                # Inputs for G3 recommendation eligibility. Not a legal-compliance claim.
                "eligibility_inputs": {
                    "truck_compatible": r.truck_compatibility.value == "compatible",
                    "within_reference_weight": not plan.overweight,
                    "provider_timing": r.timing_source.value == "provider_progress",
                },
                "checkpoint_count": len(cps),
                "checkpoints": [
                    {
                        "checkpoint_id": c.checkpoint_id,
                        "sequence": c.sequence,
                        "latitude": round(c.lat, 6),
                        "longitude": round(c.lon, 6),
                        "distance_m": round(c.distance_m, 1),
                        "distance_miles": round(c.distance_m / METERS_PER_MILE, 3),
                        "travel_time_s": round(c.travel_time_s, 1),
                        "eta": _iso(c.eta),
                        "is_origin": c.is_origin,
                        "is_destination": c.is_destination,
                        "attributed_distance_m": round(c.attributed_distance_m, 1),
                    }
                    for c in cps
                ],
            }
        )
    return {
        "trip_id": plan.trip_id,
        "origin": {
            "label": req.origin_label,
            "latitude": req.origin.lat,
            "longitude": req.origin.lon,
        },
        "destination": {
            "label": req.destination_label,
            "latitude": req.destination.lat,
            "longitude": req.destination.lon,
        },
        "departure_at": _iso(req.departure_at_utc),
        "departure_timezone": req.departure_timezone,
        "destination_timezone": plan.destination_timezone,
        "load_weight_lb": req.load_weight_lb,
        "checkpoint_interval_miles": req.interval_miles,
        "vehicle": {
            "assumed_empty_weight_lb": REFERENCE_VEHICLE.empty_weight_lb,
            "reference_gross_limit_lb": REFERENCE_VEHICLE.gross_weight_limit_lb,
            "axles": REFERENCE_VEHICLE.axles,
            "trailers_assumed": REFERENCE_VEHICLE.trailers,
            "combined_weight_lb": plan.vehicle_weight_lb,
            "routing_weight_kg": plan.vehicle_weight_kg,
            "exceeds_reference_gross_limit": plan.overweight,
        },
        "route_count": len(routes),
        "requested_route_count": REQUESTED_ROUTE_COUNT,
        "routes": routes,
        "warnings": plan.warnings,
        "weather_status": "not_implemented",
        "disclaimer": (
            "Truck routing uses TomTom restriction data for the reference vehicle. "
            "It is not a guarantee of legal compliance."
        ),
    }
