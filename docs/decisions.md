# RouteGuard — Decision Log

Status values: **Proposed** means it needs engineering review. **Accepted** means it follows directly from the brief.

| ID | Decision | Status |
|----|----------|--------|
| D-1 | Risk boundaries | Accepted (with approval check) |
| D-2 | Three routes = primary + 2 alternatives, never synthesized | Proposed |
| D-3 | Reference vehicle → TomTom `vehicleWeight` mapping | **Approved (G0.1-B brief)** |
| D-4 | Checkpoints and ETA interpolation from spans | Proposed |
| D-5 | Wind metric = sustained `wind_speed_10m` | **Approved (G0.1-B brief)** |
| D-6 | Matching an ETA to a forecast hour | Proposed |
| D-7 | Rain = `rain + showers` | Proposed |
| D-8 | Recommendation ranking and mile attribution | Accepted |
| D-9 | Departure window and forecast coverage | Proposed |
| D-10 | Imperial units requested from Open-Meteo | Proposed |
| D-11 | Geocoding disambiguation | Proposed |
| D-12 | No database. In-process cache only | Proposed |
| D-13 | Heatmap = grid cells coloured by value, not a density heatmap | Proposed |
| D-14 | Slider = all 49 frames fetched once and recoloured with feature-state | Proposed |
| D-15 | Basemap = OpenFreeMap | Proposed |
| D-16 | Open-Meteo free tier for the demo | **Proposed, needs approval** |
| D-17 | Heatmap applies the cargo rule | Proposed |
| D-18 | Routing and geocoding provider: TomTom Routing v1 and Search Geocode v2 | **Accepted, verified live 2026-12-15** |
| D-19 | No database, no auth apps; DEBUG-only throwaway SECRET_KEY | Accepted (G1) |
| D-20 | Origin time zone from coordinates (tzfpy), shown and overridable | Accepted (G2) |
| D-21 | Map container layout and lazy-loaded map chunk | Accepted (G2) |

---

### D-1 Risk boundaries
The brief's ranges overlap where they meet. We use:
- Wind: `[lower, upper)` bands, and ≥ 55 mph is No Travel.
- Rain: `<0.10`, `[0.10,0.25)`, `[0.25,0.50)`, `[0.50,1.00]`, `>1.00`.
- Snow: `<0.5`, `[0.5,1.0)`, `[1.0,2.0)`, `[2.0,3.0]`, `>3.0`.
- Cargo: strict `>` on load. Escalation only raises a level.
- Combined risk is the maximum.

The full table is in requirements.md §4. Values are compared exactly as the provider returns them, with no extra rounding.

### D-2 Route count
We send `maxAlternatives=2` (TomTom; was `alternatives=2` on HERE). If the provider returns fewer than 3 routes, we show the routes we have and add the notice `"Routing provider returned N route(s)"`. We never create routes with via-points, because those are not true alternatives and would cost extra.
*Alternative considered:* request `alternatives=3` and keep the first 3 routes that differ. Rejected because it is unnecessary.

### D-3 Reference vehicle and weight mapping (approved)
The reference vehicle is an explicit assumption, not a universal specification:
- 35,000 lb empty weight
- 80,000 lb reference gross limit
- 5 axles
- 1 trailer

Mapping to TomTom:
- `vehicleWeight` = round((35,000 + cargo_lb) × 0.45359237) kg. This is the documented total vehicle weight in kg, and the live check confirmed it via `effectiveSettings`.
- `vehicleNumberOfAxles=5` and `vehicleCommercial=true`.
- TomTom v1 has **no trailer-count parameter**, so the trailer is disclosed but not sent.

Other rules:
- Height and length stay at provider defaults.
- Implemented in `routing/domain/units.py` (`REFERENCE_VEHICLE`) with tests.
- Overweight cargo is **never clamped**. If empty + cargo > 80,000 lb (cargo > 45,000 lb), the response and UI flag that the load exceeds the reference vehicle's gross limit. The provider still receives the true combined weight.
- The UI shows "assumed empty weight 35,000 lb".
- The **risk rules always use the cargo weight**, not the gross weight.

### D-4 Checkpoints and ETAs
- Concatenate each leg's `points[]` (TomTom returns decoded `{latitude, longitude}`, so no polyline decoding is needed), and build cumulative distances with the haversine formula.
- Checkpoints go at `k × interval` miles, with k = 0..n, plus the destination.
- ETA (**verified response shape**): request `extendedRouteRepresentation=distance` and `travelTime`. TomTom returns a cumulative `progress[]` of `{pointIndex, distanceInMeters, travelTimeInSeconds}`, with 86–226 breakpoints per route in the live test. The last entry exactly equals the summary length and time.
- Each checkpoint's distance is found in the breakpoints and its time interpolated linearly between the neighbours. This uses the provider's own traffic-aware cumulative timing. (Guidance instructions are not needed.)
- Our haversine distances can differ slightly from TomTom's `distanceInMeters`. Checkpoints are placed by *our* cumulative distance at each `pointIndex`, and time comes from the breakpoints by matching `pointIndex`.
- Time is anchored to `summary.departureTime`, which is returned with the origin's local offset (e.g. `-06:00`) and converted to UTC.
- Fallback when `progress` is missing: interpolate proportionally from the summary. This is flagged in the notices, because constant average speed is less accurate.
- Limitation: no driver hours-of-service breaks are modelled.

### D-5 Wind metric (approved: sustained wind)
- Use **sustained wind at 10 m** (`wind_speed_10m`), because the brief says "wind" and not "gusts".
- Gusts (`wind_gusts_10m`) are fetched and shown for information only.
- Option B is to apply the rules to gusts. This is more conservative and would mark many more routes No Travel.

### D-6 Matching an ETA to a forecast hour
Forecast timestamps are UTC hours.
- **Wind** is an instantaneous value (see the update below on interpolation).
- **Rain and snow** are sums over the preceding hour, so we use the hour that *contains* the ETA. That is the record stamped at `floor(ETA) + 1h`, which covers `[floor(ETA), floor(ETA)+1h)`.
- The checkpoint stores the forecast timestamps it used.
- **Updated in G0.1-B (approved brief):** wind is instantaneous, so it is **linearly interpolated** between the two hourly values around the ETA. That replaces the nearest-hour rule above. Rain and snow are never interpolated. They use the preceding-hour interval that contains the ETA.
- Missing data is **never** classified as Low. A checkpoint missing any value is "no data", and its route counts as incomplete (ineligible).

### D-7 Rainfall
`rain_in_hr = rain + showers`. Both are liquid. Large-scale and convective rain are reported separately, and adding them avoids under-reporting thunderstorms. We do not use `precipitation`, because it includes snow water equivalent and would double-count snow.

### D-8 Recommendation
Follows the brief:
1. Exclude routes with any No Travel checkpoint or incomplete weather.
2. Rank eligible routes by Severe miles, then High miles, then weighted average risk (Low=1 … Severe=4), then duration, all ascending.
3. If no route is eligible, recommend none.

Miles are attributed to each checkpoint by midpoint segmentation. Ties are compared at a fixed precision: 0.1 mi for miles and 0.001 for average risk.

### D-9 Departure window and coverage
- Departure must be between now − 1 h and now + 14 days.
- A checkpoint is incomplete if its ETA hour falls outside the fetched forecast window (the forecast is about 16 days ahead) or if any value is null.
- Incomplete routes are ineligible and the UI says why.
- Past departures need archive data, which is out of scope.

### D-10 Units
- We request `wind_speed_unit=mph` and `precipitation_unit=inch`. We verified live that snowfall also comes back in inches.
- Conversion constants are still kept and documented (25.4 mm/in, 1.609344 km/h per mph) and are used for routing distances (m → mi = /1609.344).

### D-11 Geocoding
- Results are restricted to `countryCode:USA` (configurable, `USA,CAN`).
- Inputs matching `^-?\d+(\.\d+)?,\s*-?\d+(\.\d+)?$` skip geocoding.
- If geocoding returns more than one plausible result, the UI shows up to 5 candidates and the user chooses. We never guess silently.

### D-12 No database
- The app is stateless.
- Django's local-memory cache holds:
  - Geocode results for 24 h
  - Open-Meteo responses keyed by rounded coordinate (0.05°) and UTC hour window, for 30 min
- `django.contrib.admin`, auth and sessions are not installed. SQLite is not needed at all.

### D-13 Heatmap rendering
- We use a regular grid of cells across the route corridor, rendered as a `fill` layer of square polygons. Each cell is coloured by **its own forecast value** (combined risk level by default, or wind, rain or snow).
- The MapLibre `heatmap` layer is rejected, because colour comes from point density. Overlapping samples would look like higher risk.
- An optional visual softening (`fill-opacity` around 0.55, `fill-antialias`) is fine. Any interpolation is nearest-cell only, and the legend says so.

### D-14 49 frames without per-move requests
- One backend call (`POST /api/weather/corridor`) returns every cell × 49 hours × 3 variables, plus a precomputed risk level per frame, as compact arrays.
- The frontend keeps them in memory, managed by TanStack Query.
- A slider move runs `setFeatureState` on N cells (N ≤ about 600) in one `requestAnimationFrame`. There is no network request and no `setData` call.

### D-15 Basemap
OpenFreeMap "positron", a light style that makes risk colours stand out. No key is needed and attribution is automatic. MapTiler is the documented fallback.

### D-16 Open-Meteo licence (needs approval)
- We use the free endpoint, assuming the assessment demo counts as non-commercial.
- If Spotter deploys it commercially, switch to `customer-api.open-meteo.com` with an `apikey`. This is just a settings change.

### D-17 Heatmap risk includes cargo
- The combined-risk heatmap applies the same rules, including cargo escalation, for the entered load. That way a cell's colour means the same as a checkpoint colour *for that hour*.
- The legend states the hour shown and the load applied.

### D-18 Routing and geocoding provider: TomTom replaces HERE
- **Previous:** HERE Routing API v8 and HERE Geocoding & Search v7.
- **New:** TomTom **Routing API v1** `calculateRoute`. Orbis v3 has no truck travel mode, so it is not usable. Geocoding uses **Search Geocode v2** `/search/2/geocode`.
- **Reason:** HERE registration required payment details, which is outside the "no paid provisioning" constraint. The user has a TomTom Evaluation API key with Routing and Geocoding access.
- **Status:** verified live on 2026-12-15 (G0.1-B). Truck mode applied, 3 distinct routes, cumulative progress, multiple geocoding results. Evaluation quotas and licence terms are still unconfirmed (api-feasibility §C-T).
- **Unchanged:** all assessment requirements, risk thresholds, cargo escalation, checkpoint sampling, recommendation priorities, weather timestamp semantics, heatmap design, testing requirements and the 16 h budget.
- **Affected decisions:** D-2 (parameter name), D-3 (weight field), D-4 (ETA breakpoints instead of spans; no polyline decoding). All three were confirmed against live responses in G0.1-B.
- The key lives only in `backend/.env` as `TOMTOM_API_KEY` (git-ignored, never `VITE_`-prefixed, never sent to the browser).

### D-19 Foundation settings (G1)
- No database is configured (`DATABASES = {}`). `django.contrib.admin`, `auth`, `sessions` and `contenttypes` are not installed. DRF runs with no authentication classes and `UNAUTHENTICATED_USER=None`.
- `DJANGO_DEBUG` defaults to **false**. If `DJANGO_SECRET_KEY` is empty, a throwaway per-process key is used **only when DEBUG is true**. Otherwise startup fails.
- Tests use `config.settings_test`. It sets a test-only secret and blanks `TOMTOM_API_KEY` before the base settings load, so tests never see the real key.
- TypeScript is pinned to 6.0.x, because typescript-eslint 8.76 supports TypeScript < 6.1. Vite's template defaulted to TS 7 and oxlint. Oxlint was replaced by ESLint, as the brief requires.

### D-20 Departure time zone (remediation R-01)
- The departure is entered as an **origin-local** date and time. Its zone is an explicit IANA name:
  - By default it is resolved from the selected origin's coordinates with **tzfpy** (MIT licence, about a 2.6 MB wheel, no dependencies, offline). Its boundary data comes from timezone-boundary-builder, which is ODbL-licensed.
  - The zone is shown next to the time, and the user can override it.
  - `Etc/*` results (offshore) are treated as unresolved, so the user must choose a zone.
- The browser's own zone is never used. A live check with Chrome set to `Asia/Bangkok` sent `America/Chicago`, and 08:00 on 16 Dec resolved to 14:00Z.
- Conversion uses `zoneinfo`, with `tzdata` pinned so slim deployment images still work. Spring-forward gap times and fall-back overlap times are rejected with explicit codes, never shifted silently.
- ETAs are UTC instants. The UI formats them in the origin zone, and arrivals in the destination zone.

### D-21 Map layout and bundle (remediations R-04, R-05)
- **R-04 root cause.** `maplibre-gl.css` sets `.maplibregl-map { position: relative }`, which overrode the container's Tailwind `absolute inset-0`. The container collapsed to 0 px and clipped the canvas, which is why the basemap looked blank in G1.
  - The map now mounts into a full-size child of an absolutely positioned wrapper.
  - Verified in headed Chrome: hardware WebGL (ANGLE Metal), style and tiles loaded, basemap, routes, checkpoints and popup visible, attribution visible, and no console errors.
- The map re-fits to the routes when its container resizes, until the user pans or zooms.
- **R-05.** `MapWorkspace` is lazy-loaded, which cut the initial JS from 1,347 KB to 277 KB (86 KB gzipped). The MapLibre chunk itself (1.1 MB, 303 KB gzipped) still triggers Vite's warning. The warning stays visible: the earlier threshold override was removed. Further optimisation is planned for G4–G6.

### D-4 addendum (G2 implementation)
- Checkpoint targets are 0, k × interval, and the exact final length. An interior target within 1 m of the end merges into the final checkpoint.
- Geometry distance (haversine) is reconciled onto TomTom's `progress` distance anchors per stretch, so it matches TomTom exactly at every anchor and at the destination. Repeated points add zero distance. Zero-length stretches are spread evenly by point index.
- Breakpoints are validated before use:
  - The first entry is (0, 0, 0) and the last is (last point, length ± 1 m, duration ± 1 s).
  - Indices strictly increase, and distances and times never decrease.
  - If validation fails, the route keeps **labelled** approximate average-speed timing (`timing_source`).
- Where several breakpoints share one distance, the **latest** time is used. This also guarantees the formula never divides by zero.
- The destination ETA equals departure plus `travelTimeInSeconds`. The live check matched TomTom's `arrivalTime` to 0 s on all three routes.

