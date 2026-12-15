# RouteGuard — Architecture

## 1. Overview

```
Browser (React + TS + Vite + Tailwind + TanStack Query + MapLibre)
   │  JSON over HTTPS (same origin in production)
   ▼
Django + DRF (stateless; LocMemCache)          secrets: backend/.env (TOMTOM_API_KEY)
   ├── TomTom Geocoding    api.tomtom.com/search/2/geocode/{q}.json
   ├── TomTom Routing      api.tomtom.com/routing/1/calculateRoute (truck, maxAlternatives=2)
   └── Open-Meteo          api.open-meteo.com/v1/forecast (POST, multi-point)
```

The stack has no database, queue, Celery, Redis or microservices. One Django process serves the API and, in production, the built SPA through WhiteNoise.

## 2. Repository layout (proposed)

```
backend/
  manage.py  pyproject.toml (uv)  .env.example
  config/            settings.py urls.py
  routeguard/
    api/             views.py serializers.py urls.py      # thin HTTP layer
    clients/         here.py openmeteo.py                 # I/O only, typed results
    domain/          risk.py checkpoints.py eta.py
                     recommend.py corridor.py units.py    # pure, unit-tested
    services/        plan_trip.py corridor_weather.py     # orchestration
  tests/             test_risk.py test_checkpoints.py ... fixtures/
frontend/
  src/ api/ (fetchers + types)  components/ (TripForm, RouteList, RouteSummary,
       CheckpointPopup, ForecastSlider, Legend)  map/ (MapView, layers.ts,
       useRouteLayers, useCorridorLayer)  lib/ (risk colours, time fmt)
docs/
```

The domain modules have no Django or HTTP imports, which keeps them deterministic and testable.

## 3. Backend data flow: `POST /api/trips/plan`

1. **Validate** with a DRF serializer. The input is either coordinates or text. The interval must be in {10, 25, 50}. The load must be > 0 and is never clamped: above 45,000 lb cargo (80,000 lb combined) it is flagged as over the reference limit (D-3). The departure window must hold (D-9), and the departure carries an explicit IANA time zone.
2. **Geocode** any text inputs (D-11). If a match is ambiguous, return **409** `{"code":"ambiguous_location","field":…, "candidates":[…]}` so the UI can show a picker.
3. **Route.** `GET /routing/1/calculateRoute/{lat,lon}:{lat,lon}/json` (Routing v1, verified live, D-18):
   - `travelMode=truck`, `maxAlternatives=2`
   - `departAt=<UTC RFC 3339>`, `traffic=true`
   - `routeRepresentation=polyline`, `extendedRouteRepresentation=distance`, `extendedRouteRepresentation=travelTime`
   - `sectionType=travelMode`, `computeTravelTimeFor=all`
   - `vehicleWeight` (kg), `vehicleNumberOfAxles=5`, `vehicleCommercial=true`
4. **Geometry.** Concatenate leg coordinate points and build cumulative distance.
5. **Checkpoints and ETAs.** Interpolate between the cumulative `progress[]` breakpoints `{pointIndex, distanceInMeters, travelTimeInSeconds}` (D-4). Any `TRAVEL_MODE` section with `travelMode=other` becomes a route warning.
6. **Weather.**
   - Collect every checkpoint across all routes, dedupe coordinates rounded to 0.05° (finer than model resolution), and make one Open-Meteo **POST** with `start_hour` / `end_hour` covering the earliest ETA to the latest ETA + 1h.
   - Request `hourly=wind_speed_10m,wind_gusts_10m,rain,showers,snowfall`, `wind_speed_unit=mph`, `precipitation_unit=inch`, `timezone=GMT`, `timeformat=unixtime`.
   - Batch in chunks of at most 500 points (POST verified at 1,000).
7. **Match hours** (D-6) and compute risk (D-1, D-7). Every step is pure.
8. **Aggregate and recommend** (D-8).
9. **Respond.** Return GeoJSON geometry simplified for display (Douglas-Peucker, about 50 m tolerance, done server-side to keep the payload small) alongside the checkpoints.

## 4. API contracts

All times are ISO-8601 UTC (`Z`). Distances are in miles and durations in seconds.

### 4.1 `GET /api/geocode?q=<text>` (implemented in G2)

- `q` is 2–120 characters, with no control characters. Invalid input returns 400 and makes no upstream call.
- The backend calls TomTom `/search/2/geocode/{q}.json` with `countrySet=US` and `limit=5`.
- Accepted result types are Geography, Street, Point Address, Address Range and Cross Street. Nothing is auto-selected, so ambiguous names such as "Springfield" return every match.
- `timezone` is resolved offline with tzfpy. Offshore `Etc/*` zones count as unresolved (`null`).

```json
200 { "query": "Springfield",
      "results": [ { "id": "…", "label": "Springfield, MO", "latitude": 37.2155, "longitude": -93.2924,
                     "country_code": "US", "country": "United States", "region": "Missouri",
                     "municipality": "Springfield", "result_type": "Municipality",
                     "confidence": 1.0, "timezone": "America/Chicago" } ] }
```

### 4.2 `POST /api/trips/plan` (routing G2, weather and recommendation G3)

Request:

```json
{ "origin":      { "label": "Chicago, IL",   "latitude": 41.883229, "longitude": -87.632398 },
  "destination": { "label": "Nashville, TN", "latitude": 36.1663493, "longitude": -86.7790541 },
  "departure_local": "2026-12-16T08:00:00",
  "departure_timezone": "America/Chicago",
  "load_weight_lb": 20000,
  "checkpoint_interval_miles": 25 }
```

Validation and limits. Every check runs before any upstream call.

| Field | Rule |
|---|---|
| Coordinates | Finite, with valid latitude and longitude ranges |
| Origin vs destination | At least 500 m apart, and at most 4,000 mi in a straight line |
| `departure_local` | Naive origin-local wall time, interpreted only in `departure_timezone` (IANA) |
| DST | Gap and overlap times are rejected with `nonexistent_local_time` / `ambiguous_local_time` |
| Departure window | From now − 5 min to now + 14 days |
| `load_weight_lb` | Finite, between 0 and 200,000. Above 45,000 lb cargo (80,000 lb gross) it is flagged, never clamped |
| `checkpoint_interval_miles` | One of 10, 25 or 50 |

Limits on provider data:

| Item | Limit |
|---|---|
| Routes | At most 3 |
| Points per route | At most 50,000 |
| Route length | At most 6,000 km |
| Checkpoints | At most about 375 (length ÷ 10 mi) |

Rate limits (DRF scoped throttles, per client IP, in-memory): `plan` 10/min, `geocode` 60/min.

Response (abridged):

```json
{ "trip_id": "…", "departure_at": "2026-12-16T14:00:00Z", "departure_timezone": "America/Chicago",
  "destination_timezone": "America/Chicago", "load_weight_lb": 20000, "checkpoint_interval_miles": 25,
  "vehicle": { "assumed_empty_weight_lb": 35000, "reference_gross_limit_lb": 80000, "axles": 5,
               "trailers_assumed": 1, "combined_weight_lb": 55000, "routing_weight_kg": 24948,
               "exceeds_reference_gross_limit": false },
  "route_count": 3, "requested_route_count": 3, "warnings": [], "weather_status": "not_implemented",
  "routes": [ { "route_id": "route-1", "provider_index": 0, "name": "Route A",
                "distance_m": 772029, "duration_s": 26171, "no_traffic_duration_s": …, "traffic_delay_s": …,
                "departure_at": "…Z", "arrival_at": "…Z",
                "geometry": { "type": "LineString", "coordinates": [[-87.632398, 41.883229], …] },
                "timing_source": "provider_progress", "timing_breakpoint_count": 90,
                "truck_compatibility": "compatible", "unsupported_sections": [], "warnings": [],
                "eligibility_inputs": { "truck_compatible": true, "within_reference_weight": true, "provider_timing": true },
                "checkpoint_count": 21,
                "checkpoints": [ { "checkpoint_id": "route-1-cp000", "sequence": 0, "latitude": 41.883229,
                                   "longitude": -87.632398, "distance_m": 0.0, "distance_miles": 0.0,
                                   "travel_time_s": 0.0, "eta": "2026-12-16T14:00:00Z", "is_origin": true,
                                   "is_destination": false, "attributed_distance_m": 20116.8 }, … ] } ],
  "disclaimer": "Truck routing uses TomTom restriction data … not a guarantee of legal compliance." }
```

**G3 additions** (the weather is analysed in the same request; no new endpoint):

```json
checkpoint += { "segment": { "start_m": 0.0, "end_m": 20116.8, "vertex_range": [1, 152],
                             "start": [lon, lat], "end": [lon, lat] },
                "weather": { "wind_speed_mph": 7.27, "wind_gust_mph": 12.3, "rain_inches_per_hour": 0.0,
                             "snowfall_inches_per_hour": 0.0, "complete": true, "missing": [],
                             "match": { "wind_method": "interpolated", "wind_times": ["…15:00Z", "…16:00Z"],
                                        "precipitation_interval": ["…15:00Z", "…16:00Z"] } },
                "risk": { "wind_base": "low", "wind": "low", "rain": "low", "snow": "low", "combined": "low",
                          "worst_known": "low", "dominant_hazards": ["wind","rain","snow"],
                          "cargo_escalated": false, "escalation_reason": null } }
route += { "risk_summary": { "distance_m": { "low": …, "moderate": 0, "high": 0, "severe": 0, "no_travel": 0, "unknown": 0 },
                             "distance_miles": {…}, "incomplete_weather_m": 0, "weather_coverage": 1.0,
                             "worst_known_risk": "low", "average_risk": 0.0, "checkpoint_counts": {…},
                             "high_or_worse_hazard_checkpoints": { "wind": 0, "rain": 0, "snow": 0 } },
           "eligibility": { "eligible": true, "reasons": [ { "code": "NO_TRAVEL_WEATHER", "message": "…" } ], "rank": 1 },
           "is_recommended": true }
top   += { "weather_status": "complete | partial | unavailable",
           "weather": { "provider": "Weather data by Open-Meteo.com (CC BY 4.0)", "retrieved_at": "…Z",
                        "forecast_window": ["…13:00Z", "…23:00Z"], "unique_locations": 58,
                        "checkpoints_analysed": 62, "http_requests": 1, "units": { "wind": "mph", "rain": "in/h", "snowfall": "in/h" } },
           "recommendation": { "status": "recommended | none_eligible", "route_id": "route-1",
                               "ranking": ["route-1", "route-3", "route-2"], "explanation": "…", "criteria": [ … ] },
           "recommended_route_id": "route-1", "timings_ms": { "routing": …, "checkpoints": …, "weather_and_risk": …, "total": … } }
```

- `combined` is `"unknown"` when weather is incomplete, unless a known hazard is No Travel.
- `average_risk` is null unless weather coverage is complete.
- Semantics are in decisions D-22 to D-24.
- G4: every plan response has `mode: "live"`.

### 4.2a `GET /api/demo/scenario?name=mixed-risk|no-eligible-route` (G4)

- Same response shape as 4.2, plus `mode: "demo"` and a `demo` object (`scenario`, `label: "Simulated Data — Demonstration Only"`, `title`, `description`, `available_scenarios`).
- Synthetic routing and weather are injected into the real planner (decision D-25), and no provider is called.
- An unknown `name` returns 400 `validation_error`.
- Throttled to 30 requests per minute.

### 4.3 `POST /api/weather/corridor` (G5, implemented)

Request (stateless; geometry comes from the plan response, so no new routing call is made):

```json
{ "routes": [{ "coordinates": [[lon, lat], …] }, …], "load_weight_lb": 20000 }
```

- **Limits:**
  - 1–3 routes, each with 2–5,000 finite [lon, lat] points.
  - Cargo 0–200,000 lb.
  - Body ≤ 600 KB, otherwise 413.
  - 6 requests per minute per IP.
  - Polar (beyond ±75°), antimeridian-crossing, over-5,000 km and over-budget corridors are rejected with 422 `corridor_unsupported`.
  - All of these checks run before any Open-Meteo call.
- **Client thinning:** the frontend thins each route to ≤ 2,000 points before sending.

Response `200` (abridged):

```json
{ "mode": "live", "forecast_reference_at": "2026-12-15T08:00:00Z", "retrieved_at": "…Z",
  "forecast_hours": [0, …, 48], "frame_times": ["…Z" ×49], "weather_status": "complete",
  "units": {"wind": "mph", "rain": "in/h", "snow": "in/h"},
  "sampling": {"cell_count": 214, "grid_resolution_km": 25.0, "corridor_half_width_km": 37.5, "method": "…"},
  "request": {"locations": 214, "variables": 5, "hours_requested": 50, "http_requests": 3},
  "geometry": {"type": "FeatureCollection", "features": [{"id": 0, "properties": {"cell_id": "r178c-312"}, "geometry": {"type": "Polygon", …}}, …]},
  "cells": [{"id": "r178c-312", "center": [lon, lat], "wind_mph": [×49], "rain_in_per_hour": [×49],
             "snow_in_per_hour": [×49], "risk": [0–4 or null ×49]}, …],
  "warnings": [], "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)", "timings_ms": {…} }
```

- **Layout:** geometry is sent once. Each feature's `id` is its index into `cells`, and each per-cell array is aligned with `forecast_hours`.
- **Missing data:** `null` means unavailable, never zero. A `risk` of `null` is Unknown.
- **Time fields:** `forecast_reference_at` is hour 0, and it is not a model run time; Open-Meteo does not return one. `retrieved_at` is the fetch time, and it is `null` for simulated data.
- **Errors:**
  - If every location fails upstream, the endpoint returns a sanitized, retryable 503: `weather_unavailable`, with a rate-limit message when relevant.
  - A partial failure returns 200 with `weather_status: "partial"`; the affected cells are Unknown.
- **Demo endpoint:** `GET /api/demo/corridor?name=` has the same shape, with `mode: "demo"` and simulated weather. It makes no provider calls.

### 4.4 Error envelope

```json
{ "code": "…", "message": "…", "details": {…} }
```

| Status | Code | Meaning |
|--------|------|---------|
| 400 | `validation_error` | Request failed validation |
| 422 | `no_route` | TomTom found no truck route (`NO_ROUTE_FOUND`) or none was usable |
| 502 | `provider_auth_failed`, `provider_rejected_request`, `provider_invalid_response` | Credentials or allowance refused (401/403, not retried), request rejected, or malformed data |
| 504 | `provider_timeout` | Bounded timeouts: geocode 8 s, route 20 s, one retry |
| 503 | `provider_rate_limited`, `provider_unavailable` | Upstream 429 (Retry-After passed through, short waits retried once) or 5xx/connection failure (retried once) |
| 429 | `rate_limited` | RouteGuard's own per-IP throttle |
| 500 | `config_error` | Missing `TOMTOM_API_KEY`, detected at startup and per request |

## 5. Frontend

- **TripForm.** Origin and destination text inputs with a candidate picker on 409, a datetime-local input, the load, and an interval segmented control. Submits through a TanStack `useMutation`.
- **MapView.** One `maplibregl.Map` instance, created once and kept in a `useRef`. Layers are added once, on `load`. Updates use only `setData`, `setFeatureState`, `setPaintProperty` and `setLayoutProperty`.

| Source | Layers |
|--------|--------|
| `routes` (FeatureCollection, `promoteId: "id"`) | `routes-casing`, `routes-line`. Selected and recommended state comes from feature-state width and colour |
| `checkpoints` | `checkpoints-circle`, coloured by `combined` via a `match` expression, plus a hover popup |
| `corridor` (cell polygons, numeric feature `id`) | `corridor-fill` (colour from `['feature-state','color']`, computed in JS from fixed scales) and `corridor-unknown` (dashed outline where `feature-state.unknown`). Added first, so every route, checkpoint and marker layer is drawn above it |

- **ForecastTimeline (G5).**
  - A native range input from 0 to 48. Each change applies `setFeatureState` to every cell: measured at 0.1 ms for 214 cells, and repainted within two animation frames (about 33 ms), so no extra coalescing is needed.
  - The label shows the hour offset and the actual time in the origin zone.
  - Controls: layer choice, visibility, opacity, and bounded playback (D-28).
- **RouteList and RouteSummary.** Recommended badge, ineligible reasons, and miles-by-level bar.
- **Attribution.** MapLibre's attribution control is extended with TomTom and Open-Meteo.
- **State.** Plan result from TanStack Query. Selected route and frame index in local React state. No global store.
- **Risk palette.**

| Level | Colour |
|-------|--------|
| Low | green |
| Moderate | yellow |
| High | orange |
| Severe | red |
| No Travel | purple / black |
| No data | grey hatch |

## 6. Heatmap design

### Two different questions, shown separately

| | Route risk (checkpoints) | Corridor weather (heatmap) |
|-|--------------------------|---------------------------|
| Time basis | **Each checkpoint's own ETA** | **One selected hour** (hour 0 = current UTC hour when loaded, + slider offset; D-27), the same for all cells |
| Purpose | Decide and recommend | Understand the weather evolving around the trip |
| Drives recommendation | Yes | No |

The timeline shows "Forecast hour +N h" with the actual time in the origin zone, and states that route risk uses each checkpoint's ETA. The cell popup says it is not checkpoint ETA risk. The checkpoint legend reads "Checkpoint risk at ETA".

### Corridor sampling (implemented in G5, D-27)

1. **Grid:** a global grid of square cells measured in km. Rows are latitude bands, and the longitude step is scaled by cos(latitude), so cells stay square at any latitude. Cell ids `r{row}c{col}` are stable for a given resolution.
2. **Retention:** a cell is kept when its centre is within the half-width H = 1.5 cells of any route segment (37.5 km at 25 km cells). Distance is measured in a local equirectangular projection, accurate well within 1 % at this scale. Because H ≥ one cell, every route point lies inside the corridor.
3. **Adaptive size:** cells start at 25 km and grow ×1.25 until there are ≤ 300 cells, up to 120 km. Above that, if a hard maximum of 600 cells would be exceeded, the corridor is rejected; route sections are never dropped.

   | Trip (3 routes) | Cells | Cell size |
   |---|---|---|
   | Chicago–Nashville (live) | 214 | 25 km |
   | Dallas–Atlanta | 284 | 31 km |
   | Los Angeles–New York | 278 | 76 km |

4. **Weather fetch:** one fetch covers 50 hourly values (hour 0 − 1 h through hour 48), with the leading hour giving hour 0 its precipitation interval. It uses the existing Open-Meteo client: batches of 100 locations, 2 concurrent, 12 s timeout, one retry. The response must agree on order and `location_id`.

### Interpolation assumptions and limitations

- A cell shows the model value at its centre (nearest-grid), drawn as one flat colour. There is no IDW or kriging, because the model is already gridded and interpolation would invent detail that isn't there. Each value represents a model grid cell, not a roadside reading.
- Hourly values are not interpolated in time. Rain and snow are sums over the preceding hour. Wind is instantaneous.
- Missing values show as Unknown or Unavailable: grey with a dashed outline, never zero or Low.
- The model's limits apply: convective rain placement is uncertain, snowfall comes from precipitation via a fixed ratio, and terrain effects are below grid resolution.

## 7. Error handling

- Client timeouts are 10 s for TomTom and 20 s for Open-Meteo, with one retry for 5xx and connection errors only. Upstream 429 maps to 503 with a `Retry-After` header.
- Partial Open-Meteo failure (one chunk fails) marks the affected checkpoints `weather: null`. Their routes become ineligible with the reason "incomplete weather coverage", and the response carries a notice. **Nothing is replaced by mock data.**
- Routing provider warnings or restriction notices, if returned, are passed through in `notices`.
- The frontend has a per-request error banner, inline field errors (400 and 409), and keeps the previous successful result visible.

## 8. Testing strategy

| Layer | Tooling | Focus |
|-------|---------|-------|
| Domain | pytest | Boundary tables (requirements §4). Cargo escalation. Checkpoint spacing, including routes shorter than one interval and the destination at an exact multiple. Span ETA interpolation. Hour matching around :00 and :30. Ranking ties and the case where no route is eligible |
| Clients | pytest + `responses` / `httpx` mock | Parsing **recorded real responses**: Open-Meteo is recordable now, TomTom once live verification passes. Fixtures are labelled with their capture date and live under `tests/fixtures`. They are only used in tests, never at runtime. Also covers error mapping (401, 429, 5xx, timeout) |
| API | DRF test client | Validation, 409 ambiguity, response shape |
| Frontend | Vitest | Frame indexing, colour mapping, time formatting. `tsc --noEmit` and ESLint |
| Manual / perf | Chrome DevTools | Slider scrubbing ≥ 50 fps, a single map instance, no network calls during scrubbing |
| Live smoke | `manage.py smoke` | One real plan request (Chicago → Denver) against live APIs. Opt-in, never run in CI |

## 9. Deployment strategy (not executed in G0)

- **Development:** Vite dev server proxies `/api` to `localhost:8000`.
- **Production:** build the SPA, then serve it with Django and WhiteNoise from one container with gunicorn. Hosts with free tiers include Render, Fly.io and Railway. Secrets go in host environment variables, with `DEBUG=False`, `ALLOWED_HOSTS` set, and CORS disabled because it is same-origin.
- LocMemCache is per worker. That's acceptable for a demo, and a shared cache is not needed.

## 10. Known limitations

- TomTom Routing v1 and Geocoding are verified live, but Evaluation-tier quotas, expiry, rate limits and display/hosting terms are unconfirmed (api-feasibility §C-T). TomTom v1 has no trailer-count parameter.
- Tare weight and the vehicle profile are assumptions (D-3).
- The forecast is deterministic, with no probability of precipitation. Risk uses the provider's rounded values.
- ETA uses the routing provider's traffic-aware duration. It does not model driver hours of service (HOS) breaks, so long trips arrive earlier than they would in reality. **Worth flagging in the walkthrough.**
- Weather is sampled at checkpoints, so a short severe cell between checkpoints can be missed. A smaller interval reduces this.
- The Open-Meteo free tier is non-commercial, and multi-location call accounting is undocumented.
