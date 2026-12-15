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
| D-13 | Heatmap = grid cells coloured by value, not a density heatmap | Accepted (G5) |
| D-14 | Slider = all 49 frames fetched once and recoloured with feature-state | Proposed |
| D-15 | Basemap = OpenFreeMap | Proposed |
| D-16 | Open-Meteo free tier for the demo | **Proposed, needs approval** |
| D-17 | Heatmap applies the cargo rule | Proposed |
| D-18 | Routing and geocoding provider: TomTom Routing v1 and Search Geocode v2 | **Accepted, verified live 2026-12-15** |
| D-19 | No database, no auth apps; DEBUG-only throwaway SECRET_KEY | Accepted (G1) |
| D-20 | Origin time zone from coordinates (tzfpy), shown and overridable | Accepted (G2) |
| D-21 | Map container layout and lazy-loaded map chunk | Accepted (G2) |
| D-22 | Weather variables, units and forecast matching | Accepted (G3) |
| D-23 | Risk, missing weather, exposure, eligibility and ranking | Accepted (G3) |
| D-24 | Weather request budget and batching | Accepted (G3) |
| D-25 | Demonstration mode through the real engine | Accepted (G4) |
| D-26 | Dashboard layout, tokens and verification approach | Accepted (G4) |
| D-27 | Corridor sampling and forecast reference time | Accepted (G5) |
| D-28 | Corridor data contract, rendering and request budget | Accepted (G5) |
| D-29 | Client-IP throttling ignores X-Forwarded-For unless proxies are declared | Accepted (G6) |
| D-30 | Server-wide in-process provider budgets and a concurrency cap | Accepted (G6) |
| D-31 | Single-service production: Django serves the SPA; 1 Gunicorn worker | Accepted (G6) |
| D-32 | Demo storm on a 30 h cycle | Accepted (G6) |
| D-33 | Hosted live providers off until permission is confirmed (fail-closed switch) | Accepted (G7) |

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
- Status as of G5: the planned caching of geocode results and Open-Meteo responses was **not implemented**. No provider responses are cached until the provider terms allow it. Django's local-memory cache is used only by the per-IP throttles.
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

### D-22 Weather variables, units and forecast matching (G3)
- **Source:** Open-Meteo `/v1/forecast`, `hourly=wind_speed_10m,wind_gusts_10m,rain,showers,snowfall`, `timezone=GMT`, `timeformat=unixtime`, and an explicit `start_hour`/`end_hour` window.
- **Units:** native units are requested and each location's `hourly_units` is checked. Accepted units and conversions:

| Measure | Source variable(s) | Accepted units | Conversion |
|---|---|---|---|
| Sustained wind | `wind_speed_10m` | `km/h`, `mp/h` | mph = km/h ÷ 1.609344 |
| Liquid rainfall | `rain` + `showers` | `mm`, `inch` | in = mm ÷ 25.4 |
| Snowfall depth | `snowfall` | `cm`, `inch` | in = cm ÷ 2.54 |

  Any other unit makes that location Unknown.
- **Semantics:**
  - `rain` (large-scale) and `showers` (convective) are disjoint liquid amounts, so liquid rainfall is their sum.
  - `precipitation` is never used, because it also contains snow water equivalent.
  - `snowfall` is the depth of new snow, not snow depth on the ground.
  - `wind_gusts_10m` is display-only and never classified.
- **Wind** is instantaneous. The exact hourly value is used when the ETA falls on the hour; otherwise it is linearly interpolated between the two bracketing valid hours. If either is null, wind is unavailable. It is never extrapolated.
- **Precipitation** is an accumulation over the preceding hour. A record stamped T covers the right-closed interval (T−1 h, T]. An ETA t uses the first record with T ≥ t, divided by the actual interval length in hours. So 10:30 uses the 11:00 record (10:00–11:00), and exactly 10:00 uses the 10:00 record. Accumulations are never interpolated.
- **Window:** from floor(earliest ETA) − 1 h to ceil(latest ETA), clipped to now + 15 days. ETAs beyond it are Unknown, not extrapolated.
- **Nulls** stay None (Unknown) and are never replaced with 0. Negative or non-finite values, misaligned arrays and unordered timestamps reject that location.

### D-23 Risk, missing weather, exposure, eligibility and ranking (G3)
- **Thresholds** use the assessment bands exactly, on unrounded mph and in/h values, with no epsilon. Wind bands are [lo, hi). Rain Severe includes 1.00 and snow Severe includes 3.0. No Travel is strictly above those.
- **Cargo rules** use the cargo the user entered, never gross weight, and apply to wind only:
  - wind ≥ 55 mph → No Travel;
  - 45–55 mph with cargo > 30,000 lb → No Travel;
  - 35–45 mph with cargo > 40,000 lb → Severe.
  Rules are applied with `max()`, so a level never drops.
- **Combined risk** is max(adjusted wind, rain, snow), with every hazard at that level listed. With incomplete data:
  - a known No Travel hazard stands, but the checkpoint is still marked incomplete;
  - otherwise the combined risk is **Unknown**, which is never Low and never numeric. The worst known level is kept for display only.
- **Exposure:** each checkpoint's midpoint-attributed distance goes to exactly one category (Low … No Travel, or Unknown). Categories sum to the route length, and residues below 1 µm are set to 0.
  - Average risk = Σ(level × distance) ÷ length, computed only when weather is complete; otherwise it is null.
  - Coverage = complete-weather distance ÷ length.
- **Eligibility** requires all of:
  - truck-compatible travel-mode sections, with none unsupported or unknown;
  - cargo within the reference vehicle;
  - provider timing (approximate ETAs are excluded, a conservative choice of ours);
  - complete weather;
  - no No Travel distance.
  Every failing reason is returned. Eligible does not mean safe: Severe routes can be eligible, and the UI states the residual risk.
- **Ranking** sorts eligible routes ascending by (Severe metres, High metres, average risk, duration s, provider index). It has no weights. The provider index only breaks exact ties.
  - The explanation names the first criterion that separates the winner from the runner-up, and why the fastest route lost when it did.
  - With no eligible route, `recommended_route_id` is null and the reasons are listed.

### D-24 Weather request budget and batching (G3)
- **Deduplication:** forecast locations are deduplicated by exact coordinates at 1e-6° (about 0.1 m), so no spatial approximation error is introduced. All routes share the origin and destination.
- **Batching:** batches of 100 locations per GET request (verified fine; 1,000 gave HTTP 414), with at most 2 batches in flight.
- **Timeouts and retries:**
  - timeout 12 s per request (4 s connect);
  - one retry for 5xx, timeouts and connection errors;
  - for 429, one retry only if `Retry-After` ≤ 2 s;
  - other 4xx are not retried.
- **Budget:** 1,200 locations per trip, which covers three coast-to-coast routes at 10 mi (about 900). Above the budget the plan is returned without weather and with an explicit limitation. The selected interval is never changed silently.
- **Request size:** 5 variables over the trip window only (a Chicago–Nashville trip is 11 hours, not 16 days). Open-Meteo bills more than 10 variables or more than 2 weeks as several calls, so each request stays well inside one call per location by those rules. How multi-location requests count against the quota is still undocumented.
- **Caching:** none. Forecasts are fetched per plan and not persisted.
- **Failure handling:** a weather failure never discards the routes. Weather status becomes `partial` or `unavailable`, the affected checkpoints are Unknown, and no route can be recommended without complete weather.

### D-24 addendum: weather location mapping (G4 review)
- **What Open-Meteo returns:** the coordinate of the model grid cell, not the requested point. The default models are about 0.1–0.25° grids, and Open-Meteo may pick a neighbouring cell with a better elevation match. Treating the 0.5° check as proof of correct mapping would therefore be wrong.
- **The gap:** checkpoints 10 mi apart (about 0.15°) cannot be told apart by grid distance, so a swapped `location_id` would pass the 0.5° check.
- **The fix:**
  - The client now requires a location's position in the response and its `location_id` to agree (the first object has no id and is position 0).
  - Any mismatch makes that location Unknown; it is never re-mapped.
  - The 0.5° bound stays only as a sanity check against a grossly wrong cell. No tighter tolerance is used, because that could reject legitimate grid cells.
- **Remaining limitation:** a checkpoint's weather represents its whole grid cell (about 10–25 km), not the exact roadside point.

### D-25 Demonstration mode (G4)
- `GET /api/demo/scenario` calls `plan_trip` with two synthetic stand-ins: `DemoRoutingClient`, which returns TomTom-shaped, self-consistent geometry and progress, and `DemoWeatherClient`, which returns hourly series from circular weather zones.
- Everything downstream is production code: normalisation, checkpoints and ETAs, forecast matching, risk thresholds, cargo escalation, aggregation, eligibility, ranking and the serializer.
- **`mixed-risk`** (35,000 lb cargo):
  - Route A: Moderate only. Recommended.
  - Route B: fastest, with High and Severe miles. Eligible, rank 2.
  - Route C: 48 mph wind escalated to No Travel by the over-30,000 lb rule, plus missing rainfall. Ineligible.
- **`no-eligible-route`** (20,000 lb cargo): a 56 mph band, which is No Travel for any load.
- **Labelling:** the response says `mode: "demo"` and carries the label, weather provider "Simulated weather …", no provider URL and no retrieval time. The UI labels the header banner, a map strip, every popup and the footer.
- **Separation from live:** live responses carry `mode: "live"`, and demo data is held in a separate query, so it can never fill a live result.

### D-26 Dashboard layout, tokens and verification (G4)
- **Layout:** map-first, one MapLibre instance for the app's lifetime. Responsive CSS grid, with no separate mobile app.
- **Colour:**
  - Risk fills use the brief's palette; text uses darker variants with at least 4.5:1 contrast.
  - Route identities are blue, violet and dark slate, outside the risk palette. On the selected route, risk is drawn inside its identity-coloured band.
  - The muted text colour was darkened from #64748b to #5a6a7e for 4.5:1 on the canvas background.
- **Fonts:** system font stack, so no web-font requests.
- **Popups:** built from DOM nodes with `textContent` only, never HTML strings.
- **Browser tests:**
  - Playwright 1.66 with `channel: chrome`, so no browser download.
  - Live endpoints are always mocked in the page, and any unmocked call fails.
  - The data is the demo endpoint's output, relabelled as live in the test fixtures only.
- **Measured (local, one machine; not a performance guarantee):**

  | Measure | Value |
  |---|---|
  | Initial JS | 291 KB (90.5 KB gzip) |
  | Lazy map chunk | 1.1 MB (305 KB gzip) |
  | Live plan response | about 500 KB raw |
  | Demo response | 81 KB (17 KB gzip) |
  | Results rendered after the response | 82 ms |
  | Map idle (incl. 600 ms fit animation and tiles) | 1.5 s |
  | Route switch to map idle | 20–33 ms |
  | JS heap | 33 MB |

- **Production follow-up (G6):** HTTP compression, and possibly geometry simplification that keeps the risk-segment boundaries.

### D-27 Corridor sampling and forecast reference time (G5)
- **Hour 0** is the current UTC hour when the corridor is requested, giving frames 0–48 (49 frames). This replaces the G0 plan, which used the departure hour.
  - The G5 brief recommends this policy, and it keeps the view within the most reliable part of the forecast.
  - The timeline offers "Departure (+N h)" when the departure falls inside the view, and says so when it doesn't.
  - The forecast reference time, the retrieval time and the selected frame time are separate fields. Open-Meteo returns no model initialisation time, so none is shown.
- **Grid:** square cells measured in km, not degrees, so the cells don't stretch with latitude. The corridor half-width is 1.5 cells.
  - Cells are 25 km to start, close to the model grid (about 10–25 km), so finer cells would add requests without adding information.
  - Cell size grows adaptively up to 120 km, so the count stays ≤ 300 (hard maximum 600).
  - The actual resolution is shown in the UI and returned in the response.
- **Rejected inputs:** polar, antimeridian-crossing and over-5,000 km corridors are rejected explicitly rather than producing distorted cells. The contiguous US fits comfortably.
- **Limitation:** cells near a route's far edge may be partly outside the corridor width. The corridor is a visual context band, not a buffer guarantee.

### D-28 Corridor data contract, rendering and request budget (G5)
- **Contract:** cell polygons are sent once, plus cell-major arrays of 49 values per variable, with `null` for missing values.
  - Risk is computed on the backend for every cell and hour with the same `match_forecast` and `assess_checkpoint` used for route risk. Thresholds, cargo escalation, rain + showers, snowfall depth (cm → in) and the Unknown policy are therefore identical.
  - The client never sends weather or risk values.
- **Rendering:** fill colours come from JavaScript-computed feature-state over fixed scales.
  - Risk uses the risk palette.
  - Wind, rain and snow use their own fixed scales, anchored on the assessment thresholds and never rescaled per hour.
  - Unknown is grey with a dashed outline.
  - A slider move touches only feature-state, with no `setData` and no network request.
  - The heatmap sits below every route, checkpoint and marker layer, and clicking a cell does nothing if a route or checkpoint is under the pointer.
- **Data flow:** a separate TanStack query, keyed by mode and trip id (or demo scenario), runs after the route analysis.
  - A superseded request is aborted, and a late response can only fill its own key.
  - There are no automatic retries or refetches on focus or reconnect; retrying is manual.
  - Corridor data is shown only when its `mode` matches the displayed plan.
- **Request budget (live Chicago–Nashville):** 214 locations, 5 hourly variables (the shared client also fetches gusts, which are not returned), 50 hours, and 3 HTTP requests (100 + 100 + 14).
  - Open-Meteo's accounting for multi-location requests is not verified. Conservatively, assume each location counts as one call, so one corridor costs about 214 calls.
  - The 6/min per-IP throttle and the 600-cell maximum bound the cost.
- **Retention:** the server keeps no persistent cache. In the browser, corridor data is held in memory only while the trip is displayed, and released 5 minutes after it stops being used.
  - The provider-terms review (D-16) must cover this in-memory display retention as well.
- **Playback:** optional, implemented as a single timer.
  - It stops at +48 h, stops on manual input, new data or unmount, and is disabled under reduced motion.
  - It never makes requests.
- **Measured (local, one machine; not a performance guarantee):**

  | Measure | Live Chicago–Nashville | Demo (mixed-risk) |
  |---|---|---|
  | Cells × hours | 214 × 49 | 201 × 49 |
  | Backend: sampling | 5.5 ms | 2.4 ms |
  | Backend: weather fetch | 1,287 ms (3 Open-Meteo requests) | 17 ms (synthetic) |
  | Backend: risk for all cell-hours | 44 ms | 51 ms |
  | Backend: total | 1,336 ms | 70 ms |
  | Response size | 222 KB (24.9 KB gzip) | 227 KB (10.8 KB gzip) |
  | Heatmap shown after the response | 16 ms | — |
  | Slider change: feature-state update | 0.1 ms | 0.1 ms |
  | Slider change: input to painted frame | ≤ 33 ms (two animation frames) | — |
  | JS heap after the live journey | 46.9 MB | — |

- **Bundles:** initial JS 301 KB (93.5 KB gzip), lazy map chunk 1.1 MB (306 KB gzip).
- **Not measured:** sustained frames per second while scrubbing, so no FPS figure is claimed.
- **Not enabled:** HTTP compression (deferred to G6).

### D-29 Client-IP throttling and X-Forwarded-For (G6)
- **Finding F-01:** with DRF's default `NUM_PROXIES=None`, the throttle keyed on the raw client-sent `X-Forwarded-For`. Measured locally: 40 of 40 demo requests passed a 30/min limit by changing that header.
- **Decision:** `DJANGO_NUM_PROXIES` defaults to 0, so the connecting address is used. Raise it only after verifying the hosting proxy chain.
- **Trade-off:** behind a proxy that does not rewrite the connecting address, every client shares one bucket. That is safe, but stricter.

### D-30 Provider budgets and concurrency (G6)
- **Budgets:** `routing/services/budget.py` keeps fixed-window budgets that are thread-safe and all-or-nothing:
  - TomTom routes and geocodes, counted in HTTP requests
  - Open-Meteo, counted in locations: a conservative internal estimate, because Open-Meteo does not document how multi-location requests are counted
- **Before any request:** budgets are reserved before the call. Retries reserve again.
- **Concurrency:** a bounded semaphore caps simultaneous calls per provider at 4, waiting at most 15 s.
- **Exhaustion:**
  - TomTom: answers `503 provider_budget_exhausted`, pointing to the demo.
  - Open-Meteo: weather is marked unavailable, and there is no recommendation.
- **Limits:**
  - The budgets are not distributed, and they reset on restart.
  - Multiple Gunicorn workers would each hold their own, hence `workers = 1`.
  - Redis was not added, as the brief instructs.
- **Defaults:**
  - TomTom: 300 routes and 80 geocodes per day, well under the 20K/month allowances. The geocode figure is cautious because the applicable allowance is unclear.
  - Open-Meteo: 400/min, 2,500/h and 5,000/day, under its published 600/min, 5,000/h and 10,000/day.

### D-31 Single-service production (G6)
- **Shape:** the Dockerfile builds the React app and the Django runtime. WhiteNoise serves `frontend/dist` at `/`.
  - Hashed `/assets/*` files are immutable for a year.
  - HTML is `no-cache`.
  - Unknown `/api/*` paths return a JSON 404.
- **Compression:**
  - API JSON is compressed with Django `GZipMiddleware`, which is safe here: no sessions, CSRF tokens or secrets appear in responses.
  - Static files use WhiteNoise's precompressed `.gz` copies.
- **Startup:** production refuses a missing or short secret key and wildcard hosts.
- **Gunicorn:** 1 worker with 8 threads and a 90 s timeout. See [deployment.md](deployment.md).

### D-32 Demo storm on a 30 h cycle (G6)
- **Old behaviour:** the simulated corridor storm repeated every 24 h, so hours 0, 24 and 48 looked identical.
- **Change:** it now sweeps -89.2° to -84.4° over a 30 h cycle, and stays clear of the trip window as before.
- **Effect on route results:** none. Route risks, the recommendation and the labels are unchanged.
- **Regression test:** `test_demo_hours_0_24_48_are_visibly_different` covers all 24 hours of the day.

### D-33 Hosted live providers off until permission is confirmed (G7)
- **Decision:** the account owner chose synthetic-only hosting while TomTom and Open-Meteo permission for a public recruitment demo is unresolved.
- **Mechanism:** `ROUTEGUARD_LIVE_PROVIDERS=false` is enforced in three places:
  - a view permission, which runs before throttling
  - the TomTom client
  - the Open-Meteo client
- **Frontend:** `GET /api/capabilities` lets the UI explain the restriction instead of failing silently.
- **Not a fallback:** demo data is never substituted for live results.
- **Trade-off:** the hosted app does not meet the live-routing requirement until the switch is turned on. This is reported as a conditional release.

