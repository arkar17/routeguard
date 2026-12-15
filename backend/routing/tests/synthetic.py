"""Synthetic TomTom-shaped payloads. Generated here; no provider data is copied."""

from routing.domain.geo import cumulative_distances_m
from routing.domain.models import LatLon

MILE = 1609.344


def straight_points(n: int, start=(36.0, -87.0), step_deg=0.01) -> list[LatLon]:
    """Points heading due north, roughly 1.11 km apart for step_deg=0.01."""
    return [LatLon(start[0] + i * step_deg, start[1]) for i in range(n)]


def route_payload(
    points: list[LatLon],
    *,
    speed_mps: float = 25.0,
    progress_every: int = 5,
    travel_modes: list[tuple[int, int, str]] | None = None,
    departure="2026-12-16T08:00:00-06:00",
    progress: list[dict] | None = None,
    include_progress: bool = True,
) -> dict:
    """One TomTom-like route whose summary is consistent with its geometry."""
    cumulative = cumulative_distances_m(points)
    length = round(cumulative[-1])
    duration = round(length / speed_mps)
    if progress is None:
        indices = sorted({*range(0, len(points), progress_every), len(points) - 1})
        progress = [
            {
                "pointIndex": i,
                "distanceInMeters": round(cumulative[i]) if i < len(points) - 1 else length,
                "travelTimeInSeconds": round(cumulative[i] / speed_mps)
                if i < len(points) - 1
                else duration,
            }
            for i in indices
        ]
    from datetime import datetime, timedelta

    dep = datetime.fromisoformat(departure)
    arr = dep + timedelta(seconds=duration)
    modes = travel_modes or [(0, len(points) - 1, "truck")]
    route = {
        "summary": {
            "lengthInMeters": length,
            "travelTimeInSeconds": duration,
            "trafficDelayInSeconds": 0,
            "noTrafficTravelTimeInSeconds": duration,
            "departureTime": dep.isoformat(),
            "arrivalTime": arr.isoformat(),
        },
        "legs": [
            {
                "summary": {},
                "points": [{"latitude": p.lat, "longitude": p.lon} for p in points],
            }
        ],
        "sections": [
            {
                "startPointIndex": s,
                "endPointIndex": e,
                "sectionType": "TRAVEL_MODE",
                "travelMode": m,
            }
            for s, e, m in modes
        ],
    }
    if include_progress:
        route["progress"] = progress
    return route


def routes_response(*routes: dict) -> dict:
    return {"formatVersion": "0.0.12", "routes": list(routes)}


def three_distinct_routes() -> dict:
    return routes_response(
        route_payload(straight_points(60)),
        route_payload(straight_points(70, start=(36.0, -86.5))),
        route_payload(straight_points(80, start=(36.0, -86.0))),
    )


def geocode_payload(*items: tuple[str, float, float, str]) -> dict:
    return {
        "summary": {"numResults": len(items)},
        "results": [
            {
                "type": "Geography",
                "id": f"id-{i}",
                "entityType": entity,
                "matchConfidence": {"score": 1},
                "address": {
                    "freeformAddress": label,
                    "countryCode": "US",
                    "country": "United States",
                    "countrySubdivisionName": label.split(", ")[-1],
                    "municipality": label.split(", ")[0],
                },
                "position": {"lat": lat, "lon": lon},
            }
            for i, (label, lat, lon, entity) in enumerate(items)
        ],
    }


# --- Synthetic Open-Meteo-shaped responses (generated; no provider data copied) -----------


def openmeteo_handler(weather=None, *, calls=None, units=None):
    """MockTransport handler answering any multi-location forecast request.

    ``weather(lat, lon, t_unix)`` returns (wind_kmh, rain_mm, showers_mm, snow_cm); any
    element may be None. Objects are returned in request order with ``location_id`` on all
    but the first, as the live API does.
    """
    from datetime import UTC, datetime, timedelta

    import httpx

    weather = weather or (lambda lat, lon, t: (10.0, 0.0, 0.0, 0.0))
    unit_meta = {
        "time": "unixtime",
        "wind_speed_10m": "km/h",
        "wind_gusts_10m": "km/h",
        "rain": "mm",
        "showers": "mm",
        "snowfall": "cm",
        **(units or {}),
    }

    def handler(request):
        if calls is not None:
            calls.append(request)
        q = request.url.params
        lats = [float(x) for x in q["latitude"].split(",")]
        lons = [float(x) for x in q["longitude"].split(",")]
        start = datetime.fromisoformat(q["start_hour"]).replace(tzinfo=UTC)
        end = datetime.fromisoformat(q["end_hour"]).replace(tzinfo=UTC)
        times = []
        t = start
        while t <= end:
            times.append(int(t.timestamp()))
            t += timedelta(hours=1)
        out = []
        for i, (lat, lon) in enumerate(zip(lats, lons, strict=True)):
            rows = [weather(lat, lon, t) for t in times]
            obj = {
                "latitude": round(lat, 2),
                "longitude": round(lon, 2),
                "hourly_units": unit_meta,
                "hourly": {
                    "time": times,
                    "wind_speed_10m": [r[0] for r in rows],
                    "wind_gusts_10m": [None if r[0] is None else r[0] * 1.5 for r in rows],
                    "rain": [r[1] for r in rows],
                    "showers": [r[2] for r in rows],
                    "snowfall": [r[3] for r in rows],
                },
            }
            if i:
                obj["location_id"] = i
            out.append(obj)
        return httpx.Response(200, json=out[0] if len(out) == 1 else out)

    return handler
