# RouteGuard — Requirements

Spotter AI Full Stack Developer assessment: weather-aware truck routing.
Status: G0 (requirements and API feasibility). No application code exists yet.

## 1. Constraints

| ID | Constraint |
|----|-----------|
| C1 | At most 4 calendar days and 16 working hours |
| C2 | React frontend (mandatory) |
| C3 | Django backend (mandatory) |
| C4 | Correctness and clarity over features. No overengineering |
| C5 | Out of scope: authentication, payments, admin portals, user accounts, unrelated features |
| C6 | No mock data silently replacing live data. No fabricated API responses |
| C7 | No credentials in the repo. No paid provisioning. No deployment during G0 |

Evaluation weights: 40% routing/weather/risk/recommendation logic, 40% UI/map/heatmap smoothness and performance, 15% code quality, 5% docs and walkthrough.

## 2. Functional requirements

### Inputs

| ID | Requirement | Validation |
|----|-------------|-----------|
| FR-1 | Origin | Free text, geocoded with TomTom. "lat,lng" is also accepted. If the match is ambiguous, the user picks from the candidates |
| FR-2 | Destination | Same as FR-1. Must not equal the origin |
| FR-3 | Departure date and time | Browser-local `datetime-local`. Sent as a UTC instant **plus the explicit IANA time zone** (e.g. `America/Chicago`) for display. Must be ≥ now − 1 h and ≤ now + 14 days. Checkpoints past the forecast horizon count as incomplete coverage |
| FR-4 | Cargo load weight (lb) | Number > 0, never clamped. If 35,000 lb empty + cargo > 80,000 lb, flag "exceeds reference vehicle gross limit" (D-3) |
| FR-5 | Checkpoint interval | Exactly one of 10, 25 or 50 miles |

### Processing

| ID | Requirement |
|----|-------------|
| FR-6 | Request three truck routes: the primary route plus 2 alternatives. If the routing provider (TomTom) returns fewer, show what came back with a notice. Never synthesize routes |
| FR-7 | Generate checkpoints at every interval along each route's decoded geometry. Always include the origin (0 mi) and the destination (final distance) |
| FR-8 | Give each checkpoint its own ETA, interpolated along the route from the routing provider's distance/time breakpoints (TomTom guidance offsets; D-4), so speed varies along the route |
| FR-9 | Fetch the Open-Meteo hourly forecast that matches each checkpoint's ETA (see D-6) |
| FR-10 | Apply the wind, rain, snow and cargo rules (§4) to each checkpoint |
| FR-11 | Aggregate risk per route: miles at each level, distance-weighted average risk, maximum level, and coverage completeness |
| FR-12 | Recommend the best eligible route (§5), or none |

### Output and UI

| ID | Requirement |
|----|-------------|
| FR-13 | Map showing all routes. The recommended route is highlighted and the user can select any route |
| FR-14 | Checkpoints coloured by combined risk. A popup shows ETA, wind, rain, snow, each risk and any cargo escalation |
| FR-15 | Per-route summary: distance, duration, arrival, miles by level, eligibility and reasons |
| FR-16 | Weather heatmap over the trip corridor for one selected forecast hour |
| FR-17 | Forecast slider from 0 to 48 h (49 hourly frames). G5 (D-27): hour 0 is the current forecast hour, with a jump to departure when it is in range. It drives FR-16 with no new network request per movement |
| FR-18 | Clear error states for geocoding failure, no route, provider failure, rate limiting and partial weather coverage |
| FR-19 | Visible attribution for TomTom, Open-Meteo (CC BY 4.0) and basemap / OpenStreetMap |

## 3. Non-functional requirements

| ID | Requirement |
|----|-------------|
| NFR-1 | Slider scrubbing stays smooth (target ≥ 50 fps on a laptop) and never re-creates the map |
| NFR-2 | A typical plan request (about 1,000 mi) responds in under 5 s |
| NFR-3 | API keys live only on the backend (`.env`, never committed). The browser never sees the TomTom key (`TOMTOM_API_KEY` in `backend/.env`, no `VITE_` prefix) |
| NFR-4 | Risk logic is pure and deterministic, with table-driven boundary tests |
| NFR-5 | Stateless backend. No database is required (D-12) |

## 4. Risk rules and boundary interpretation

The assessment's ranges overlap or leave gaps at their edges. RouteGuard uses half-open intervals `[lower, upper)` for wind. It keeps the inclusive "Severe" upper bounds exactly as written for rain and snow. Values are compared in the units shown, after provider rounding.

Wind (sustained 10 m wind speed in mph, see D-5):

| Level | Range |
|-------|-------|
| Low | w < 25 |
| Moderate | 25 ≤ w < 35 |
| High | 35 ≤ w < 45 |
| Severe | 45 ≤ w < 55 |
| No Travel | w ≥ 55 |

Rain (inches in the hour, rain + showers, see D-7):

| Level | Range |
|-------|-------|
| Low | r < 0.10 |
| Moderate | 0.10 ≤ r < 0.25 |
| High | 0.25 ≤ r < 0.50 |
| Severe | 0.50 ≤ r ≤ 1.00 |
| No Travel | r > 1.00 |

Snowfall (inches of snow in the hour):

| Level | Range |
|-------|-------|
| Low | s < 0.5 |
| Moderate | 0.5 ≤ s < 1.0 |
| High | 1.0 ≤ s < 2.0 |
| Severe | 2.0 ≤ s ≤ 3.0 |
| No Travel | s > 3.0 |

Cargo escalation (load L is the cargo weight in lb, compared with strict ">"):

| Condition | Result |
|-----------|--------|
| w ≥ 55 | No Travel regardless of L (already true from the base wind rule) |
| 45 ≤ w < 55 and L > 30,000 | No Travel |
| 35 ≤ w < 45 and L > 40,000 | Severe |

Escalation only raises a level. It never lowers one: `wind_final = max(wind_base, escalated)`.

Example: L = 30,000 exactly is not escalated. L = 30,001 at 45 mph gives No Travel.

Combined risk: `combined = max(wind_final, rain, snow)` on the ordinal scale Low=1, Moderate=2, High=3, Severe=4, No Travel=5.

Required boundary tests: 24.99, 25, 34.99, 35, 44.99, 45, 54.99, 55 mph. Rain 0.099, 0.10, 0.25, 0.50, 1.00, 1.001. Snow 0.49, 0.5, 1.0, 2.0, 3.0, 3.01. Loads 30,000, 30,001, 40,000, 40,001.

## 5. Recommendation policy

1. A route is ineligible if any checkpoint is No Travel, or if any checkpoint has incomplete weather (missing values, or an ETA outside the forecast window).
2. Eligible routes are ranked lexicographically by:
   1. Fewest Severe miles
   2. Fewest High miles
   3. Lowest distance-weighted average risk
   4. Shortest travel duration
3. If no route is eligible, there is no recommendation. Every route is still shown with its ineligibility reasons.

Mile attribution: each checkpoint covers the stretch from the midpoint with its previous checkpoint to the midpoint with its next one, so the stretches sum exactly to the route length. Ties in miles are compared after rounding to 0.1 mi. Average risk is compared after rounding to 0.001.

## 6. Traceability

| Req | Design (architecture.md) | Decision | Plan gate | Test |
|-----|--------------------------|----------|-----------|------|
| FR-1, 2 | §4.1 `/api/geocode` | D-11 | G2 | geocode client parsing (recorded) |
| FR-3 | §4.2 validation | D-9 | G2 | serializer tests |
| FR-4 | §4.2, routing weight mapping | D-3 | G2 | serializer and weight conversion tests |
| FR-5 | §4.2 | — | G2 | serializer tests |
| FR-6 | §3 routing client | D-2 | G2 | client test (<3 routes path) |
| FR-7 | §3 checkpoints | D-4 | G2 | checkpoint geometry tests |
| FR-8 | §3 ETA model | D-4 | G2 | span interpolation tests |
| FR-9 | §3 weather client | D-5, D-6, D-7 | G3 | hour-matching tests |
| FR-10 | §3 risk engine | D-1 | G3 | boundary table tests |
| FR-11, 12 | §3 recommender | D-8 | G3 | ranking and eligibility tests |
| FR-13–15 | §5 frontend | — | G4 | manual and walkthrough |
| FR-16, 17 | §6 heatmap | D-13, D-14 | G5 | frame-indexing unit test and fps check |
| FR-18 | §7 errors | — | G2–G6 | error-path tests |
| FR-19 | §5 attribution | D-15 | G4 | manual |
