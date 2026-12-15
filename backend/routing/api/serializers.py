"""Request validation and response shaping. Limits are documented in docs/architecture.md §4."""

import math
from datetime import UTC, datetime, timedelta

from rest_framework import serializers

from routing.domain.checkpoints import SUPPORTED_INTERVALS_MILES
from routing.domain.departure import DepartureTimeError, local_departure_to_utc
from routing.domain.geo import haversine_m
from routing.domain.models import LatLon
from routing.domain.recommendation import CATEGORIES, INELIGIBILITY_TEXT
from routing.domain.units import METERS_PER_MILE, REFERENCE_VEHICLE
from routing.services.trip_planner import REQUESTED_ROUTE_COUNT, PlanRequest, TripPlan
from routing.services.weather_analysis import (
    PROVIDER_ATTRIBUTION,
    PROVIDER_URL,
    CheckpointWeather,
    RouteWeather,
)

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


def _level(level) -> str | None:
    return level.label if level is not None else None


def _opt(value: float | None, digits: int) -> float | None:
    # Display rounding only; classification already used the unrounded value.
    return round(value, digits) if value is not None else None


def _segment(seg) -> dict | None:
    if seg is None:
        return None
    return {
        "start_m": round(seg.start_m, 1),
        "end_m": round(seg.end_m, 1),
        "vertex_range": [seg.first_vertex, seg.end_vertex],
        "start": [round(seg.start.lon, 6), round(seg.start.lat, 6)],
        "end": [round(seg.end.lon, 6), round(seg.end.lat, 6)],
    }


def _checkpoint_weather(w: CheckpointWeather | None) -> dict:
    if w is None:
        return {"weather": None}
    m, k = w.match, w.risk
    return {
        "weather": {
            "wind_speed_mph": _opt(m.wind_mph, 2),
            "wind_gust_mph": _opt(m.gust_mph, 2),
            "rain_inches_per_hour": _opt(m.rain_in_per_hour, 4),
            "snowfall_inches_per_hour": _opt(m.snow_in_per_hour, 4),
            "complete": m.complete,
            "missing": list(m.missing),
            "match": {
                "wind_method": m.wind_method,
                "wind_times": [_iso(t) for t in m.wind_times],
                "precipitation_interval": [_iso(t) for t in m.precip_interval]
                if m.precip_interval
                else None,
            },
        },
        "risk": {
            "wind_base": _level(k.wind_base),
            "wind": _level(k.wind),
            "rain": _level(k.rain),
            "snow": _level(k.snow),
            "combined": _level(k.combined) or "unknown",
            "worst_known": _level(k.worst_known),
            "dominant_hazards": list(k.dominant_hazards),
            "cargo_escalated": k.cargo_escalated,
            "escalation_reason": k.escalation_reason,
        },
    }


def _route_risk(rw: RouteWeather | None, reasons, rank: int | None) -> dict:
    if rw is None:
        return {"risk_summary": None, "eligibility": None}
    e = rw.exposure
    return {
        "risk_summary": {
            "distance_m": {c: e.distance_m[c] for c in CATEGORIES},
            "distance_miles": {c: round(e.distance_m[c] / METERS_PER_MILE, 2) for c in CATEGORIES},
            "incomplete_weather_m": e.incomplete_m,
            "weather_coverage": e.coverage,
            "worst_known_risk": _level(e.worst_known),
            "average_risk": e.average_risk,
            "checkpoint_counts": e.checkpoint_counts,
            "high_or_worse_hazard_checkpoints": e.hazard_checkpoints,
        },
        "eligibility": {
            "eligible": not reasons,
            "reasons": [{"code": r.value, "message": INELIGIBILITY_TEXT[r]} for r in reasons],
            "rank": rank,
        },
    }


def serialize_plan(plan: TripPlan) -> dict:
    req = plan.request
    wx = plan.weather
    rec = wx.recommendation if wx else None
    routes = []
    for planned in plan.routes:
        r, cps = planned.route, planned.checkpoints
        rw = wx.routes.get(r.route_id) if wx else None
        reasons = rec.ineligible.get(r.route_id, []) if rec else []
        rank = rec.ranking.index(r.route_id) + 1 if rec and r.route_id in rec.ranking else None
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
                **_route_risk(rw, reasons, rank),
                "is_recommended": bool(rec and rec.route_id == r.route_id),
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
                        "segment": _segment(c.segment),
                        **_checkpoint_weather(rw.checkpoints[i] if rw else None),
                    }
                    for i, c in enumerate(cps)
                ],
            }
        )
    return {
        "mode": "live",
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
        "weather_status": wx.status if wx else "not_requested",
        "weather": {
            "provider": PROVIDER_ATTRIBUTION,
            "provider_url": PROVIDER_URL,
            "retrieved_at": _iso(wx.retrieved_at) if wx.retrieved_at else None,
            "forecast_window": [_iso(t) for t in wx.window] if wx.window else None,
            "unique_locations": wx.unique_locations,
            "checkpoints_analysed": wx.checkpoint_count,
            "http_requests": wx.http_requests,
            "units": {"wind": "mph", "rain": "in/h", "snowfall": "in/h"},
        }
        if wx
        else None,
        "recommendation": {
            "status": rec.status,
            "route_id": rec.route_id,
            "ranking": rec.ranking,
            "explanation": rec.explanation,
            "criteria": [
                "fewest Severe-risk miles",
                "fewest High-risk miles",
                "lowest distance-weighted average risk",
                "shortest travel time",
            ],
        }
        if rec
        else None,
        "recommended_route_id": rec.route_id if rec else None,
        "timings_ms": {k: round(v, 1) for k, v in plan.timings_ms.items()},
        "disclaimer": (
            "Truck routing uses TomTom restriction data for the reference vehicle. "
            "It is not a guarantee of legal compliance. Weather risk is based on forecasts at "
            "sampled checkpoints, can miss localised hazards and does not guarantee safe driving "
            "conditions. Driver rest breaks are not modelled."
        ),
    }


# --- G5: corridor weather -----------------------------------------------------------------

CORRIDOR_MAX_POINTS = 5_000


class CorridorRouteSerializer(serializers.Serializer):
    coordinates = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
        min_length=2,
        max_length=CORRIDOR_MAX_POINTS,
    )

    def validate_coordinates(self, value):
        for lon, lat in value:
            if not (math.isfinite(lon) and math.isfinite(lat)) or abs(lat) > 90 or abs(lon) > 180:
                raise serializers.ValidationError("Coordinates must be finite [lon, lat] pairs.")
        return value


class CorridorRequestSerializer(serializers.Serializer):
    """Route geometry already returned by /api/trips/plan; no new routing request is made."""

    routes = CorridorRouteSerializer(many=True, allow_empty=False, max_length=3)
    load_weight_lb = serializers.FloatField(min_value=0, max_value=200_000)

    def validate_load_weight_lb(self, value):
        if not math.isfinite(value):
            raise serializers.ValidationError("Cargo weight must be a finite number.")
        return value

    def route_points(self) -> list[list[LatLon]]:
        return [
            [LatLon(lat, lon) for lon, lat in r["coordinates"]]
            for r in self.validated_data["routes"]
        ]


def serialize_corridor(fc, *, mode: str, attribution: str) -> dict:
    """Geometry once (GeoJSON, feature id = index into ``cells``); per-cell arrays of 49
    values aligned with ``forecast_hours``. null = unavailable; risk null = Unknown."""
    cells = fc.corridor.cells
    return {
        "mode": mode,
        "forecast_reference_at": _iso(fc.reference_at),
        "retrieved_at": _iso(fc.retrieved_at) if fc.retrieved_at and mode == "live" else None,
        "forecast_hours": list(range(len(fc.frame_times))),
        "frame_times": [_iso(t) for t in fc.frame_times],
        "weather_status": fc.status,
        "units": {"wind": "mph", "rain": "in/h", "snow": "in/h"},
        "risk_levels": ["low", "moderate", "high", "severe", "no_travel"],
        "sampling": {
            "cell_count": len(cells),
            "grid_resolution_km": round(fc.corridor.cell_km, 2),
            "corridor_half_width_km": round(fc.corridor.half_width_km, 2),
            "method": "Square grid cells (km) whose centre lies within the half-width of any route",
        },
        "request": {
            "locations": len(cells),
            "variables": fc.variable_count,
            "hours_requested": len(fc.frame_times) + 1,  # one leading hour for hour 0 rainfall
            "http_requests": fc.http_requests,
        },
        "geometry": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": i,
                    "properties": {"cell_id": c.id},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[round(x, 5), round(y, 5)] for x, y in c.ring]],
                    },
                }
                for i, c in enumerate(cells)
            ],
        },
        "cells": [
            {
                "id": c.id,
                "center": [round(c.center.lon, 5), round(c.center.lat, 5)],
                "wind_mph": [_opt(v, 1) for v in s.wind_mph],
                "rain_in_per_hour": [_opt(v, 3) for v in s.rain_in],
                "snow_in_per_hour": [_opt(v, 3) for v in s.snow_in],
                "risk": s.risk,
            }
            for c, s in zip(cells, fc.series, strict=True)
        ],
        "warnings": fc.warnings,
        "attribution": attribution,
        "timings_ms": {k: round(v, 1) for k, v in fc.timings_ms.items()},
    }
