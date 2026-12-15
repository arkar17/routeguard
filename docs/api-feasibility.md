# RouteGuard: Third-Party API Feasibility

Researched on 2026-12-15. **Updated 2026-12-15 (G0.1-A):** routing and geocoding provider changed from HERE to TomTom (D-18). **G0.1-B (same day): TomTom Routing v1 and Geocoding verified live. See §A–§B.**

Originally researched on 2026-12-15. "Verified live" means a real request succeeded from this machine. "Docs" means the fact comes from official documentation. "Unverified" means it could not be confirmed.

## Summary

| Provider | Feasible | Live status | Blocker |
|----------|----------|-------------|---------|
| **TomTom Routing v1** (selected, D-18) | Yes | **Verified live.** Truck mode, 3 distinct routes, cumulative `progress` | Evaluation quota and terms not confirmed |
| **TomTom Geocoding (Search v2 geocode)** | Yes | **Verified live.** Multiple results returned | Same |
| ~~HERE Routing v8 / Geocoding v7~~ | Superseded | Never verified (HTTP 401 without key) | Registration required payment details |
| Open-Meteo Forecast | Yes | **Verified live.** Multi-point hourly requests work over GET and POST | None for non-commercial use |
| MapLibre GL JS | Yes | npm `maplibre-gl@6.22.0` confirmed in the registry | None |
| OpenFreeMap basemap | Yes, per docs | Not fetched live | None |

---

## A. TomTom Routing API — **verified live 2026-12-15 (G0.1-B)**

Selected version: **Routing API v1, Calculate Route** (`GET /routing/1/calculateRoute/{origin}:{destination}/json`).

Why v1 and not the newer Orbis v3:
- TomTom recommends Orbis for new integrations, but Orbis v3 Calculate Route (`POST /maps/orbis/routing/routes/calculate`) documents `travelMode` only as `car` or `taxi`. It has **no truck mode**, no axle parameters and no commercial-vehicle parameters.
- v1 is the only documented TomTom routing version with real truck routing. The live call below confirmed `travelMode=truck` was applied.

Sources:
- https://docs.tomtom.com/routing-api/documentation/tomtom-maps/calculate-route
- https://docs.tomtom.com/routing-api/documentation/tomtom-maps/product-information/introduction
- https://docs.tomtom.com/routing-api/documentation/tomtom-orbis-maps/v3/calculate-route
- https://docs.tomtom.com/pricing

The old developer.tomtom.com URLs now redirect with 301 to docs.tomtom.com.

### Live evidence (sanitized; the key was sent only as a query parameter and redacted from all output)

Request:
- `GET /routing/1/calculateRoute/41.883229,-87.632398:36.1663493,-86.7790541/json` (Chicago, IL → Nashville, TN, both geocoded live)
- Parameters:
  - `travelMode=truck`, `maxAlternatives=2`, `departAt=2026-12-16T14:00:00Z`, `traffic=true`
  - `vehicleWeight=24948` (35,000 lb empty + 20,000 lb test cargo = 55,000 lb → kg), `vehicleNumberOfAxles=5`, `vehicleCommercial=true`
  - `routeRepresentation=polyline`, `extendedRouteRepresentation=distance`, `extendedRouteRepresentation=travelTime`
  - `sectionType=travelMode`, `sectionType=traffic`, `computeTravelTimeFor=all`, `report=effectiveSettings`

Response:
- **HTTP 200** in 3.7 s, `formatVersion` 0.0.12.
- `report.effectiveSettings` echoed `travelMode=truck`, `vehicleWeight=24948`, `vehicleNumberOfAxles=5`, `vehicleCommercial=true`, `maxAlternatives=2`, and `departAt=2026-12-16T14:00:00.000Z`.

| Route | Distance | Travel time | Traffic delay | No-traffic time | Departure → arrival (provider local offset) | Points | `progress` entries | TRAVEL_MODE sections |
|---|---|---|---|---|---|---|---|---|
| R0 | 479.7 mi (772,030 m) | 7.22 h (26,001 s) | 0 s | 25,416 s | 08:00 → 15:13:21 −06:00 | 7,031 | 86 | 1, all `truck` |
| R1 | 445.9 mi (717,571 m) | 8.37 h (30,126 s) | 57 s | 28,374 s | 08:00 → 16:22:06 −06:00 | 7,086 | 226 | 1, all `truck` (+11 TRAFFIC) |
| R2 | 518.1 mi (833,778 m) | 8.18 h (29,440 s) | 0 s | 27,974 s | 08:00 → 16:10:40 −06:00 | 6,998 | 139 | 1, all `truck` (+1 TRAFFIC) |

- **Three routes came back, and they are genuinely different.** Comparing points rounded to 3 decimals (about 110 m), the pairs share R0–R1 3.3%, R0–R2 3.1% and R1–R2 20.2% of points.
- No restriction warnings were returned. Every route had a single `TRAVEL_MODE` section of `truck`. If TomTom cannot route part of the trip as a truck, it marks that section's `travelMode` as `other` (docs). We will treat that as a warning to show the user.
- No rate-limit or quota headers were returned. The only relevant header was `tracking-id`.

### Normalization strategy (verified response shapes)

| Concern | TomTom v1 | RouteGuard handling |
|---|---|---|
| Coordinates | `routes[].legs[].points[]` = `{latitude, longitude}` objects, already decoded | Concatenate legs and convert to GeoJSON `[lng, lat]` |
| Distance | `summary.lengthInMeters` (integer m) | ÷ 1609.344 → miles |
| Duration | `summary.travelTimeInSeconds` includes traffic. Also `noTrafficTravelTimeInSeconds`, `historicTrafficTravelTimeInSeconds`, `liveTrafficIncidentsTravelTimeInSeconds`, `trafficDelayInSeconds` | Use `travelTimeInSeconds` and show the traffic delay |
| Departure and arrival | `summary.departureTime` / `arrivalTime` in RFC 3339 **with the origin's local UTC offset** (e.g. `-06:00`) | Parse with the offset and store as UTC |
| **Cumulative progress** | `progress[] = {pointIndex, distanceInMeters, travelTimeInSeconds}`, *cumulative from the origin*. It always includes the first and last point, and is sparse in between (86–226 entries per route), with an entry wherever speed changes. The last entry equals the summary length and time exactly | **ETA strategy (D-4):** find a checkpoint's distance in the `progress` breakpoints and interpolate time linearly between the two neighbours. Speed is constant between breakpoints, so this uses TomTom's own cumulative timing |
| Restrictions | `sections[]` with `sectionType=TRAVEL_MODE`, where `travelMode` is `truck` or `other` | `other` becomes a route warning: "part of this route may not be truck-legal" |
| Traffic | `sections[]` with `sectionType=TRAFFIC` (plus `simpleCategory`, `delayInSeconds`) | Informational only |
| Fewer than 3 routes | `maxAlternatives` is an *upper bound* (0–5) | Show what comes back, add a notice, never duplicate a route (D-2) |

### Vehicle parameters (v1, documented)

| Parameter | Unit / type | Used |
|---|---|---|
| `vehicleWeight` | kg, integer | Yes: (35,000 lb + cargo) × 0.45359237, rounded |
| `vehicleNumberOfAxles` | integer | Yes: 5 |
| `vehicleCommercial` | boolean | Yes: true |
| `vehicleAxleWeight` | kg | No (not part of the approved reference vehicle) |
| `vehicleLength` / `Width` / `Height` | metres (length includes trailers) | No (left at defaults) |
| `vehicleLoadType`, `vehicleAdrTunnelRestrictionCode`, `vehicleMaxSpeed`, `vehicleEngineType` | — | No |
| Trailer count | **No such parameter in v1** | The 1-trailer assumption is disclosed only. It is not sent |

## B. TomTom Geocoding — **verified live 2026-12-15**

Selected endpoint: `GET /search/2/geocode/{query}.json?countrySet=US&limit=5`, documented at https://docs.tomtom.com/search-api/documentation/geocoding-service/geocode.

| Request | Status | Result |
|---|---|---|
| `Chicago, IL` | **200** | `Chicago, IL` (41.883229, −87.632398), `Geography/Municipality`, matchConfidence 1 |
| `Nashville, TN` | **200** | 5 of 12 results. Top: `Nashville, TN` (36.1663493, −86.7790541), Municipality, confidence 1. Then Downtown Nashville (Neighbourhood, 0.953) and 3 cross streets (0.738–0.896) |
| `Springfield` | **200** | 5 of 99 results. **Five municipalities all at confidence 1** (MO, IL, MA, VA, OR) |
| Orbis Geocoding v2, `GET /maps/orbis/places/geocode` (header key, `TomTom-Api-Version: 2`) ×2 | **400** | `Missing required Attributes header.` Not pursued, because the legacy endpoint covers our needs |

Findings:
- Results contain `address.freeformAddress`, `position{lat, lon}`, `type`, `entityType` and `matchConfidence.score`.
- **There is no time-zone field**, and the Geocode docs list no time-zone parameter. The departure time zone is therefore taken explicitly from the browser and sent as a UTC instant. TomTom's routing response returns the origin's local offset, which we use for display.
- Handling multiple results (D-11):
  - Prefer `Geography` results.
  - If more than one result is tied at the top confidence, or a `Municipality` result is close in confidence to another (within 0.05), return them as candidates for the user to pick. "Springfield" proves this case is real.
- The page notes that `score`, `typeahead` and `queryType` are deprecated. We don't use them.

## C-T. TomTom account, quota and licensing (Evaluation key)

> **G6 update:**
> - The account owner reports the account plan is **Freemium**, and the key's billing type is shown as **Evaluation**.
> - The verified facts and the open questions are now in [provider-terms.md](provider-terms.md). That file supersedes the "unconfirmed" rows below where they differ.
> - Public-demo permission remains unresolved.

| Item | Status |
|---|---|
| Authentication | **Confirmed.** The key works for Routing v1 and Search/Geocode v2 |
| Free allowance | Docs: Routing API and Geocoding API each show **"Free 20K monthly"**, with "no credit card needed" (https://docs.tomtom.com/pricing). **Whether this applies to an *Evaluation* key is not confirmed.** Evaluation and Freemium may differ |
| Requests used in G0.1-B | 6 total: 3 successful legacy geocodes, 1 successful truck route, and 2 failed Orbis geocodes (HTTP 400, missing header). G0.1-A made none |
| What happens when quota runs out | **Not confirmed.** Docs list 403 (key not valid for the request) and 429 (too many requests). The pricing FAQ asks "do requests fail or do I get charged?", but the answer could not be read |
| QPS limits | **Not confirmed.** No rate-limit headers were observed |
| Evaluation expiry | **Not confirmed.** The account owner should check the TomTom developer dashboard |
| Public demo hosting, third-party basemap, caching, attribution | **Not confirmed.** The terms page (https://docs.tomtom.com/legal/terms-and-conditions) returned no readable body. The v1 introduction mentions plotting route geometry "on map tiles from TomTom (or other map suppliers)". That is a usage hint, not a licence grant. The plan is to show a "Routing © TomTom" attribution, not to store responses beyond the in-memory cache, and to confirm the terms in the dashboard before deployment |

Raw provider responses are kept only in a local scratch directory. They are **not committed**, because the redistribution rights are unconfirmed.

---

## Appendix — HERE (superseded, kept for the record)

HERE was the original G0 choice. It was replaced because **HERE registration required payment details** (D-18). The findings below are historical and are not used by the implementation.

### A-old. HERE Routing API v8

Sources:
- Official OpenAPI spec, version 8.166.1, downloaded from https://router.hereapi.com/v8/openapi (most facts below come from it)
- https://docs.here.com/routing/docs/routing-v8-truck-routing
- https://docs.here.com/routing/docs/routing-v8-vehicle-properties
- https://docs.here.com/routing/docs/routing-v8-get-started
- https://docs.here.com/routing/docs/routing-v8-route-section
- https://docs.here.com/routing/docs/routing-v8-span
- https://docs.here.com/routing/reference/routing-api-v8-calculateroutes

| Topic | Finding |
|-------|---------|
| Endpoint | `GET https://router.hereapi.com/v8/routes` |
| Truck mode | `transportMode=truck`. Vehicle data goes in `vehicle[...]` deep-object parameters. `truck[...]` is deprecated in favour of `vehicle[...]` |
| Weights | `vehicle[grossWeight]`: "Gross vehicle weight, including trailers and shipped goods when loaded at capacity, specified in kilograms". `vehicle[currentWeight]`: "Current vehicle weight, including trailers and shipped goods currently loaded, specified in kilograms". If one is missing it defaults to the other, and to 0 if both are missing. `vehicle[payloadCapacity]` is the "Allowed payload capacity, including trailers, specified in kilograms" |
| Other dimensions | Integers. Height, length and width are in **cm**. Also `weightPerAxle`, `axleCount`, `trailerCount`, `tunnelCategory`, `shippedHazardousGoods` |
| **Cargo vs GVW** | HERE has **no cargo-only weight parameter**. Our input is *cargo* weight in lb. HERE's `currentWeight` is the **whole combination** in kg. Mapping: `currentWeight_kg = round((tare_lb + cargo_lb) × 0.45359237)`. Tare is an assumption that needs approval (D-3). The risk rules use the **cargo** weight exactly as the user enters it |
| Alternatives | `alternatives`: integer, min 0, **max 6**, default 0, "Number of alternative routes to return aside from the optimal route". We send `alternatives=2` to get three routes. The docs say alternatives are "not guaranteed" in some conditions. **Code must handle 1–2 routes** (D-2) |
| Geometry | `return=polyline` returns a Flexible Polyline per **section**. A route may have several sections (ferries, vias), so concatenate them in order |
| Polyline libraries | Spec: https://github.com/heremaps/flexible-polyline . PyPI `flexpolyline` 0.1.0 and npm `@here/flexpolyline` 0.1.4 are both confirmed in the registries. We decode on the backend only |
| Summaries | `return=summary` (also `travelSummary`). Summary fields: `duration`, `length` (m), `baseDuration` |
| Spans | `spans=` enum includes `length`, `duration`, `baseDuration`, `typicalDuration`, `maxSpeed`, `segmentRef`, `names`, `truckAttributes`, `notices`… Spans need `return=polyline`. Each span has an `offset` (an index into the polyline) plus the requested fields. We request `spans=length,duration` to interpolate ETAs per segment |
| Departure time | `departureTime`: RFC 3339 (e.g. `2026-12-16T08:00:00Z`) or `any`. It is time-aware, so traffic and time-dependent truck restrictions apply. With `any`, time-dependent truck restrictions are ignored, so we never send `any`. Response `departure.time` and `arrival.time` are RFC 3339 in the local timezone of each place. We normalise them to UTC |
| Auth | `apiKey` query parameter, or an OAuth 2 bearer token (JWT from OAuth 1.0a client-credentials). We use apiKey, held server-side only |
| Errors | The OpenAPI operation lists 200, 400, 401, 403, **429** and 500. Bodies follow `SimpleErrorResponseSchema` (`error`, `error_description`) or `RoutingErrorResponse` (title, status, code, cause, action, correlationId). Notices in a 200 response (e.g. violated restrictions) must be surfaced |
| Pricing and quota | **Unverified.** https://www.here.com/pricing shows only "HERE Base Plan" and a free sign-up. No transaction counts, RPS limits or card requirement could be read. Terms: https://legal.here.com/en-gb/terms (not reviewed). **Action:** the account owner should confirm free-tier limits, the card requirement, and the terms for showing HERE routes on a non-HERE basemap, at sign-up |
| Demo usage | One plan uses 1 routing call (3 routes) and 0–2 geocode calls. Even a small free tier easily covers an assessment demo |

### B-old. HERE Geocoding & Search API v7

Sources:
- https://docs.here.com/geocoding-and-search/docs/introduction-to-here-geocoding-search-api-v7
- https://docs.here.com/geocoding-and-search/docs/here-geocoding-and-search-api-v7-endpoints
- https://docs.here.com/geocoding-and-search/docs/result-types

| Topic | Finding |
|-------|---------|
| Endpoint | `GET https://geocode.search.hereapi.com/v1/geocode?q=…&in=countryCode:USA&limit=5&apiKey=…`. The host exists: without a key it answers HTTP 401 with a JSON body. Endpoints `/autosuggest`, `/discover`, `/revgeocode` and `/lookup` are also documented |
| Ambiguity | The response has an `items` array "from the top choice to least-likely match". Each item carries a `resultType` (`houseNumber`, `street`, `locality`, `administrativeArea`, `place`, `postalCodePoint`, …), with `position` and `address.label`. A `scoring.queryScore` field is commonly returned, but our research **did not verify it in the docs**, so we will not depend on it |
| Strategy | 1 item: use it. More than 1 item: return up to 5 candidates for the user to pick. 0 items: 422 "location not found". Country filter `in=countryCode:USA` (ISO alpha-3, comma list allowed, e.g. `USA,CAN`) |

## C. Open-Meteo Forecast API

Sources:
- https://open-meteo.com/en/docs
- https://open-meteo.com/en/terms
- https://open-meteo.com/en/pricing
- https://open-meteo.com/en/licence

### Verified live on 2026-12-15 (`api.open-meteo.com/v1/forecast`)

- 3 coordinates in one GET (`latitude=a,b,c&longitude=x,y,z`) return a **JSON list** of 3 location objects.
- `hourly=wind_speed_10m,wind_gusts_10m,rain,showers,snowfall,precipitation&wind_speed_unit=mph&precipitation_unit=inch&timezone=GMT&timeformat=unixtime&forecast_hours=49` returned 49 hourly values. Units came back as `mp/h`, and **`snowfall` was reported in `inch`**, which confirms that `precipitation_unit=inch` also converts snowfall. The docs don't say this explicitly.
- The first timestamp was the start of the current UTC hour (04:00Z at a request time of 04:37Z).
- `forecast_days=16` returned 384 hours, so the maximum horizon is about 16 days.
- Batch sizes:
  - 100 points over GET: OK, 1.5 s, 201 KB
  - 300 points over GET: OK, 1.9 s, 602 KB, URL 4.1 k characters
  - **1,000 points over GET: HTTP 414 URI Too Large**
  - **1,000 points over POST (form-encoded): OK**
- The coordinates returned are snapped to the model grid (requested 41.88, −87.63 → returned 41.8795, −87.6497).
- G3 (2026-12-15): in a multi-location response, the **first object has no `location_id`** and every later object carries its 0-based request index (`1`, `2`, …). RouteGuard maps by that index and also checks that the grid cell is within 0.5° of the requested point.
- `start_hour` outside the provider range returns HTTP 400 with `{"error":true,"reason":"Parameter 'start_hour' is out of allowed range from … to …"}`. The range was about 92 days back to about 16 days ahead.

### From the docs

| Topic | Finding |
|-------|---------|
| Time semantics | `rain`, `showers`, `snowfall`, `precipitation`: **sum over the preceding hour**, so the 14:00 value covers 13:00–14:00. `wind_speed_10m`: **instantaneous** at the timestamp. `wind_gusts_10m`: maximum over the preceding hour |
| Rain vs showers | `rain` is large-scale precipitation and `showers` is convective. Both are liquid. `precipitation` is the total of rain, showers and snow (as water equivalent) |
| Snowfall | Native unit is cm of snow. "For the water equivalent in millimeter, divide by 7". The rule needs snow *depth* per hour, which is what `snowfall` gives |
| Unit conversions (exact) | 1 in = 25.4 mm = 2.54 cm. 1 mph = 1.609344 km/h. **G3 implementation requests native units** (no unit parameters) and converts in the backend from each response's `hourly_units`: `km/h`, `mm`, `cm` (verified live 2026-12-15). Any other unit string rejects that location (Unknown), never guessed. This avoids relying on the undocumented behaviour that `precipitation_unit` also changes snowfall |
| Time parameters | `timezone=GMT` with `timeformat=unixtime` makes UTC matching trivial. `start_hour` / `end_hour` (`yyyy-mm-ddThh:mm`) select an exact window. `forecast_hours` / `past_hours` count from the current hour. `past_days` goes up to 92 |
| Models | The default `best_match` (`auto`) uses NOAA RRFS in North America, on top of GFS, ICON and IFS. GFS/RRFS resolution is 3–25 km, updated hourly. HRRR is listed as being discontinued |
| Quotas (free) | Non-commercial only. < 600 calls/min, 5,000/h, 10,000/day, 300,000/month, per IP. A request with > 10 variables, or > 2 weeks for one location, counts as several calls. **How multi-location requests are counted is not documented.** We assume the worst case and cache aggressively |
| Commercial | Needs a paid plan and an `apikey` against `customer-api.open-meteo.com` with the same syntax. An assessment demo is arguably non-commercial, but this needs approval (D-16) |
| Attribution | CC BY 4.0. Show a "Weather data by Open-Meteo.com" link next to the data |

## D. MapLibre GL JS and basemap

Sources:
- https://maplibre.org/maplibre-gl-js/docs/
- https://maplibre.org/maplibre-gl-js/docs/API/classes/GeoJSONSource/
- https://maplibre.org/maplibre-gl-js/docs/API/classes/Map/
- https://maplibre.org/maplibre-style-spec/layers/
- https://maplibre.org/maplibre-style-spec/sources/
- https://openfreemap.org
- https://www.maptiler.com/cloud/pricing/
- https://operations.osmfoundation.org/policies/tiles/

| Topic | Finding |
|-------|---------|
| Package | `maplibre-gl` 6.22.0 (registry). v6 is ESM-only. No access token. Vite needs the worker setup covered in the docs |
| Routes and checkpoints | A `geojson` source plus `line` and `circle` layers. `GeoJSONSource.setData()` or `updateData()` replaces data without re-creating the map. `setPaintProperty` and `setFilter` handle selection and highlight |
| Fast per-frame recolouring | `map.setFeatureState({source, id}, {...})` works on sources whose features have ids (`promoteId` / `generateId`), and paint expressions can read `['feature-state', 'k']`. This updates rendering **without re-parsing GeoJSON in the worker**, which is the right tool for 49 frames. Caveat from the docs: feature-state is not allowed in `filter`, and state may need re-applying after `setData` |
| Heatmap layer | The `heatmap` layer colours pixels by `heatmap-density`, a weighted sum of nearby points (`heatmap-weight`, `-radius`, `-intensity`). It is **density-based**: clustered samples look "hotter" whatever their values, so it is misleading for risk. Not used for risk (D-13) |
| Basemap: **OpenFreeMap** (chosen) | No key, no registration, commercial use allowed, "no limits" on map views on the public instance. Attribution: "OpenFreeMap © OpenMapTiles Data from OpenStreetMap" (MapLibre shows it automatically). Style URL `https://tiles.openfreemap.org/styles/positron` (check the URL in G4) |
| MapTiler (fallback) | Free plan: 100k requests and 5k sessions per month, account needed, no card, non-commercial, logo required |
| OSM raster tiles | Not suitable. The tile policy requires a unique User-Agent, forbids bulk use, and access can be withdrawn |
| demotiles.maplibre.org | Low-detail demo tiles with no published usage policy. Not suitable |
