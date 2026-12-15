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
| **G2 Routing and checkpoints** | **Done.** Location search, truck routes, checkpoints with ETAs, route map |
| G3 Weather, risk and recommendation | Next |
| G4 Core UI | Planned |
| G5 Corridor heatmap and slider | Planned |
| G6 Hardening, deploy and walkthrough | Planned |

What works today:
- Search and select an origin and destination. Ambiguous names list every match; nothing is auto-selected.
- Choose an origin-local departure. The time zone is resolved from the origin, shown, and can be overridden.
- Plan up to three TomTom truck routes, and compare distance, drive time, arrival and truck compatibility.
- See checkpoints every 10, 25 or 50 miles, each with its own ETA, on the map.

Weather is shown as **"Weather analysis pending"**. There are no risk levels and no recommendation until G3.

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
```

CI (`.github/workflows/ci.yml`) runs the same steps. It needs no TomTom credential and uses no provider quota.

## API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Liveness: `{"status":"ok","service":"routeguard-api"}`. No external calls |
| GET | `/api/geocode?q=` | TomTom location search: normalized candidates with time zones (60/min per IP) |
| POST | `/api/trips/plan` | Truck routes with checkpoints, ETAs and attributed distances (10/min per IP) |

Contracts, limits and error codes are in [docs/architecture.md](docs/architecture.md#4-api-contracts). `/api/weather/corridor` is planned for G5.

## Key assumptions and limitations

- **Reference vehicle:**
  - 35,000 lb empty, 80,000 lb gross limit, 5 axles, 1 trailer.
  - TomTom receives `vehicleWeight` = empty weight + cargo, in kg.
  - Risk rules always use the cargo weight you enter.
  - Overweight loads are flagged, never clamped.
- **Wind** uses sustained 10 m wind speed. Rain and snow use preceding-hour totals. All times are handled in UTC internally.
- **TomTom Evaluation key:** quotas, expiry and terms for public hosting or third-party basemaps are not yet confirmed (see `docs/api-feasibility.md` §C-T).
- **ETAs** interpolate TomTom's traffic-aware cumulative `progress` breakpoints. The destination ETA matches TomTom's arrival time exactly. Driver hours-of-service breaks are not modelled.
- **Departure** is entered in the origin's local time. DST gap and overlap times are rejected, never shifted.
- **Truck compatibility** reflects TomTom's restriction data for the reference vehicle. It is not a legal-compliance guarantee.
- Origin time zones come from tzfpy (MIT); its boundary data is © timezone-boundary-builder contributors (ODbL).

## Attribution

- Routing and geocoding © TomTom.
- Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0).
- Basemap: OpenFreeMap © OpenMapTiles, data © OpenStreetMap contributors.
