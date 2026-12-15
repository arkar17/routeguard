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

### 4.1 `GET /api/geocode?q=<text>`

```json
200 { "candidates": [ { "label": "Chicago, IL, United States", "lat": 41.88, "lng": -87.63, "result_type": "locality" } ] }
```

### 4.2 `POST /api/trips/plan`

Request:

```json
{ "origin": { "query": "Chicago, IL" } | { "lat": 41.88, "lng": -87.63, "label": "…" },
  "destination": { … },
  "departure_time": "2026-12-16T14:00:00Z",
  "cargo_weight_lb": 42000,
  "checkpoint_interval_mi": 25 }
```

Response `200`:

```json
{
  "generated_at": "…",
  "inputs": { …echo…, "assumed_tare_lb": 35000, "routing_vehicle_weight_kg": 34927 },
  "routes": [{
    "id": "r0", "label": "Route A",
    "geometry": { "type": "LineString", "coordinates": [[lng, lat], …] },
    "summary": { "distance_mi": 1003.4, "duration_s": 53120,
                 "departure_time": "…", "arrival_time": "…" },
    "risk": { "miles_by_level": { "low": 900.1, "moderate": 80.0, "high": 23.3, "severe": 0, "no_travel": 0 },
              "weighted_avg": 1.124, "max_level": "high",
              "coverage_complete": true, "eligible": true, "ineligible_reasons": [] },
    "checkpoints": [{
      "seq": 0, "distance_mi": 0.0, "lat": 41.88, "lng": -87.63, "eta": "…",
      "weather": { "wind_mph": 12.3, "gust_mph": 20.1, "rain_in": 0.0, "snow_in": 0.12,
                   "wind_hour": "…", "precip_hour": "…" } | null,
      "risk": { "wind_base": "low", "wind": "low", "cargo_escalated": false,
                "rain": "low", "snow": "low", "combined": "low" } | null,
      "attributed_miles": 12.5 }]
  }],
  "recommendation": { "route_id": "r1" | null, "rank": ["r1","r0"], "reason": "Fewest severe miles (0.0) …" },
  "notices": [ "Routing provider returned 2 routes" ],
  "attribution": [ "TomTom", "Open-Meteo.com (CC BY 4.0)" ]
}
```

### 4.3 `POST /api/weather/corridor`

Request:

```json
{ "routes": [[[lng, lat], …], …], "start_time": "2026-12-16T14:00:00Z", "cargo_weight_lb": 42000 }
```

- The client sends the simplified route geometry it received from the plan response. That keeps the server stateless.
- `start_time` is the departure time floored to the hour.

Response `200`:

```json
{ "start_time": "…", "hours": 49, "cell_size_deg": 0.25,
  "cells": [ { "id": 0, "lat": 41.75, "lng": -87.5 }, … ],
  "frames": { "wind_mph": [[…N…] ×49], "rain_in": [...], "snow_in": [...],
              "level": [[0..5 per cell] ×49] },          // 0 = no data
  "valid_hours": 49 }
```

Arrays are flat and frame-major. About 600 cells × 49 hours × 4 fields is roughly 120k numbers, around 400 KB of JSON or under 100 KB gzipped, so it is acceptable without a binary format.

### 4.4 Error envelope

```json
{ "code": "…", "message": "…", "details": {…} }
```

| Status | Code | Meaning |
|--------|------|---------|
| 400 | `validation_error` | Request failed validation |
| 409 | `ambiguous_location` | More than one geocoding match |
| 422 | `location_not_found` or `no_route` | Nothing to work with |
| 502 | `upstream_error` (provider named in details) | A provider failed |
| 503 | `upstream_rate_limited` | Upstream 429 |
| 500 | `config_error` | Missing `TOMTOM_API_KEY`, detected at startup and per request |

## 5. Frontend

- **TripForm.** Origin and destination text inputs with a candidate picker on 409, a datetime-local input, the load, and an interval segmented control. Submits through a TanStack `useMutation`.
- **MapView.** One `maplibregl.Map` instance, created once and kept in a `useRef`. Layers are added once, on `load`. Updates use only `setData`, `setFeatureState`, `setPaintProperty` and `setLayoutProperty`.

| Source | Layers |
|--------|--------|
| `routes` (FeatureCollection, `promoteId: "id"`) | `routes-casing`, `routes-line`. Selected and recommended state comes from feature-state width and colour |
| `checkpoints` | `checkpoints-circle`, coloured by `combined` via a `match` expression, plus a hover popup |
| `corridor` (cell polygons, `promoteId: "id"`) | `corridor-fill`. Colour comes from `['feature-state','v']` with a `step` / `match` per variable |

- **ForecastSlider.** Range 0–48. `onInput` stores the frame index in a ref, and a coalesced `requestAnimationFrame` applies `setFeatureState` for every cell (D-14). The label shows absolute UTC and local time.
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
| Time basis | **Each checkpoint's own ETA** | **One selected hour** (departure + slider offset), the same for all cells |
| Purpose | Decide and recommend | Understand the weather evolving around the trip |
| Drives recommendation | Yes | No |

The UI labels the heatmap "Forecast at 16 Dec 18:00 UTC (+4 h)" so it can't be mistaken for route risk. The checkpoint popup states its ETA-specific hour.

### Corridor sampling

1. Take each route's simplified geometry and the corridor half-width H, which defaults to 40 km.
2. Choose a cell size Δ ∈ {0.1°, 0.2°, 0.25°, 0.5°} as the smallest one that keeps the cell count ≤ 600, the payload and Open-Meteo budget. Δ ≈ 0.1–0.25° is about 10–28 km, close to model resolution (3–25 km), so finer sampling adds no information.
3. Snap the grid to multiples of Δ, so the same cells recur across requests and the cache can hit. Keep a cell if its centre is within H of any route; point-to-segment distance over a coarse index is enough at this scale, so Shapely isn't needed.
4. Fetch 49 hours from `start_hour` = the departure hour, through one or two POST requests.

### Interpolation assumptions and limitations

- A cell shows the model value at its centre (nearest-grid). There is no IDW or kriging, because the model is already gridded and interpolation would invent detail that isn't there.
- Hourly values are not interpolated in time. Rain and snow are sums over the preceding hour. Wind is instantaneous.
- Cells beyond the forecast horizon show "no data".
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
