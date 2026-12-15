# RouteGuard — Weather-Aware Truck Routing

RouteGuard compares up to three truck routes between two US locations. For each route it:
- generates distance-based checkpoints and gives each one its own ETA
- matches the hourly weather forecast to each ETA
- applies wind, rain, snow and cargo-weight risk rules
- recommends the safest eligible route

A corridor weather map with a 0–48 h slider shows how conditions develop around the trip.

Built for the Spotter AI Full Stack Developer assessment.

| Layer | Stack |
|-------|-------|
| Backend | Python 3.13 (uv), Django 6.1, Django REST Framework, pytest |
| Frontend | React 19, TypeScript 6 (strict), Vite 8, Tailwind CSS 4, TanStack Query 5, MapLibre GL JS 6 |
| Providers | TomTom Routing API v1 (truck) and Geocoding, Open-Meteo forecast, OpenFreeMap basemap |

## Current status

| Gate | Status |
|------|--------|
| G0 Requirements and API feasibility | Done |
| G0.1 TomTom live validation | Done. Truck routing returns 3 distinct routes with cumulative timing |
| G1 Foundation | Done. Health endpoint, app shell, CI |
| G2 Routing and checkpoints | Done. Location search, truck routes, checkpoints with ETAs, route map |
| G3 Weather, risk and recommendation | Done. Checkpoint forecasts, risk levels, exposure miles, eligibility, recommended route |
| G4 Professional UI and demo scenario | Done. Responsive dashboard, map and checkpoint details, labelled demo, browser tests |
| **G5 Corridor heatmap and slider** | **Done.** Corridor weather grid, 0–48 h timeline, risk/wind/rain/snow layers |
| G6 Hardening, deploy and walkthrough | Planned |

What works today:
- Search and select an origin and destination. Ambiguous names list every match; nothing is auto-selected.
- Choose an origin-local departure. The time zone is resolved from the origin, shown, and can be overridden.
- Plan up to three TomTom truck routes, and compare distance, drive time, arrival and truck compatibility.
- See checkpoints every 10, 25 or 50 miles, each with its own ETA and forecast, on the map.
- Get weather risk per checkpoint and per route (miles at each level), eligibility, and a recommended route with a plain-language reason.
- Open **Demo scenario** in the header to see every risk level, a cargo escalation, an ineligible route and a "no recommended route" case.

- Explore the **corridor forecast** under the map: weather across the trip corridor at any hour from +0 to +48 h, as combined risk, sustained wind (mph), rainfall (in/h) or snowfall (in/h).

### Corridor forecast vs route risk
- **Two separate questions:**
  - **Route risk:** weather at each checkpoint's own ETA. It decides exposure miles, eligibility and the recommendation.
  - **Corridor forecast:** weather across the whole corridor at one selected hour.
- **The slider changes only the corridor view.** It never changes the departure, ETAs, checkpoint risk, eligibility or the recommendation, and it makes no requests. To change the departure or cargo, run a new analysis.
- **Hour 0:** the current UTC hour when the corridor loaded. Times are shown in the origin's time zone. "Departure (+N h)" jumps to your departure if it falls inside the 48 h view.
- **Sampling:**
  - Square cells of 25 km (larger for long trips, as shown in the UI), kept when within 1.5 cells of any route. The live Chicago–Nashville corridor is 214 cells.
  - Each cell is one model forecast point, not a roadside reading.
  - Missing data is grey with a dashed outline and is never shown as Low.
- **Loading:** the corridor loads separately after the route results, so a corridor failure never affects them; retry it from the timeline.

### Interface
- **Layout:**
  - From 1280 px: three columns (planner | map | route comparison), each side column scrolling on its own.
  - 768–1279 px: planner beside the map, with results below.
  - Phones: stacked, with a map at least 340 px tall that uses two-finger gestures so the page still scrolls.
- **Recommended vs selected:** "Recommended" is the backend's ranking. "Viewing on map" is only the route you are inspecting; selecting a route never changes the recommendation.
- **Accessibility (smoke-checked, not a formal WCAG audit):**
  - Labelled fields with errors linked to them, a keyboard combobox for location search, visible focus, and status/alert announcements.
  - Risk is always shown as text next to its colour; text colours have at least 4.5:1 contrast.
  - Animations are reduced when the system asks for reduced motion.

### Demonstration mode
- `GET /api/demo/scenario?name=mixed-risk|no-eligible-route` feeds original synthetic routes and weather through the **same** pipeline as live planning: checkpoints, ETA matching, thresholds, cargo rules, exposure, eligibility and ranking. Nothing is hard-coded.
- It makes no TomTom or Open-Meteo calls; only basemap tiles are loaded.
- Its corridor timeline uses simulated weather that changes hour by hour: a storm band sweeps the corridor outside the trip window, so the routes' own ETA risks stay exactly as designed.
- Every view is labelled **"Simulated Data — Demonstration Only"**. The route geometry is illustrative, not navigation guidance.
- It is never used as a fallback for live planning. Use "Return to live planning" to leave it.

Design documents are in [`docs/`](docs/):
- [requirements](docs/requirements.md)
- [architecture](docs/architecture.md)
- [API feasibility](docs/api-feasibility.md)
- [decisions](docs/decisions.md)
- [plan](docs/implementation-plan.md)

## Prerequisites

- Python 3.13 and [uv](https://docs.astral.sh/uv/) ≥ 0.9
- Node.js ≥ 22 (developed on 24) and npm
- A TomTom API key with Routing and Geocoding access (https://developer.tomtom.com)

## Configure credentials

```bash
cp backend/.env.example backend/.env   # skip if backend/.env already exists
```

Edit `backend/.env` in your editor and set `TOMTOM_API_KEY=<your key>`.

The key is used **only by the Django backend**:
- `backend/.env` is git-ignored.
- The browser never receives the key, and no `VITE_` variable exists for it.
- Open-Meteo and OpenFreeMap need no key.

Other settings (see `backend/.env.example`):

| Variable | Default | Notes |
|----------|---------|-------|
| `DJANGO_DEBUG` | `false` | Set `true` for local development |
| `DJANGO_SECRET_KEY` | — | **Required when DEBUG is false.** In DEBUG mode a throwaway key is generated |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated |

## Run locally

Backend, on http://127.0.0.1:8000:

```bash
cd backend
uv sync
DJANGO_DEBUG=true uv run python manage.py runserver
```

Frontend, on http://localhost:5173. Vite proxies `/api` to Django.

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. The header shows **API connected** when Django is reachable, and **API unavailable** with a Retry button when it is not.

## Test and check

Backend:

```bash
cd backend
uv run pytest                                      # no live API calls; the real key is never loaded
uv run ruff check . && uv run ruff format --check .
DJANGO_DEBUG=true uv run python manage.py check
```

Frontend:

```bash
cd frontend
npm run lint
npm run typecheck
npm run build
npm run test:e2e   # Playwright browser journeys
```

- `npm run test:e2e` uses the installed Google Chrome, so no browser is downloaded.
- It starts the backend with the TomTom key blanked, mocks the live endpoints in the browser, and takes its data from the provider-free demo endpoint.
- Screenshots and Playwright output go to the gitignored `artifacts/` folder.

CI (`.github/workflows/ci.yml`) runs the backend and frontend checks above (not the browser journeys). It needs no TomTom credential and uses no provider quota.

## API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Liveness: `{"status":"ok","service":"routeguard-api"}`. No external calls |
| GET | `/api/geocode?q=` | TomTom location search: normalized candidates with time zones (60/min per IP) |
| POST | `/api/trips/plan` | Truck routes with checkpoints and ETAs, checkpoint weather risk, exposure miles, eligibility and the recommendation (10/min per IP) |
| GET | `/api/demo/scenario?name=` | Labelled synthetic scenario through the real engine; no provider calls (30/min per IP) |
| POST | `/api/weather/corridor` | 0–48 h corridor forecast for plan geometry: cells, hourly wind/rain/snow and risk (≤ 3 routes, ≤ 600 KB, 6/min per IP) |
| GET | `/api/demo/corridor?name=` | Simulated corridor forecast for a demo scenario; no provider calls |

Contracts, limits and error codes are in [docs/architecture.md](docs/architecture.md#4-api-contracts).

## Key assumptions and limitations

- **Reference vehicle:**
  - 35,000 lb empty, 80,000 lb gross limit, 5 axles, 1 trailer.
  - TomTom receives `vehicleWeight` = empty weight + cargo, in kg.
  - Risk rules always use the cargo weight you enter.
  - Overweight loads are flagged, never clamped.
- **Weather (Open-Meteo):**
  - Sustained 10 m wind is interpolated to each checkpoint ETA.
  - Rain (rain + showers) and snowfall are taken from the hourly accumulation interval that contains the ETA.
  - Native units (km/h, mm, cm) are converted exactly, and all times are UTC.
  - Gusts are shown but not classified.
- **Risk:**
  - Assessment thresholds and cargo rules, applied to the cargo weight you enter.
  - Checkpoint risk = worst of wind, rain and snow.
  - Missing weather is **Unknown, never Low**.
- **Recommendation:**
  - Ranks only eligible routes, by fewest Severe miles, then fewest High miles, then lowest distance-weighted average risk, then shortest time.
  - Ineligible routes: truck compatibility not confirmed, overweight, approximate ETAs, incomplete weather, or any No Travel checkpoint.
  - "Recommended" is not "safe". Forecasts are uncertain, and checkpoints every 10–50 mi can miss localised hazards.
- **Corridor forecast:**
  - It is an approximation drawn as flat model-grid cells; nothing is interpolated between samples.
  - It covers the next 48 h only.
  - Forecasts are uncertain.
  - One corridor is about 200–300 Open-Meteo locations. How Open-Meteo counts multi-location requests toward quota is not verified.
- **Decision support, not a guarantee:** RouteGuard is a decision-support prototype, not a guarantee of safe travel.
- **Open-Meteo licence:** the free API is non-commercial. Whether a public demo qualifies is unresolved.
- **TomTom Evaluation key:** quotas, expiry and terms for public hosting or third-party basemaps are not yet confirmed (see `docs/api-feasibility.md` §C-T).
- **ETAs** interpolate TomTom's traffic-aware cumulative `progress` breakpoints. The destination ETA matches TomTom's arrival time exactly. Driver hours-of-service breaks are not modelled.
- **Departure** is entered in the origin's local time. DST gap and overlap times are rejected, never shifted.
- **Truck compatibility** reflects TomTom's restriction data for the reference vehicle. It is not a legal-compliance guarantee.
- Origin time zones come from tzfpy (MIT); its boundary data is © timezone-boundary-builder contributors (ODbL).

## Attribution

- Routing and geocoding © TomTom.
- Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0).
- Basemap: OpenFreeMap © OpenMapTiles, data © OpenStreetMap contributors.
