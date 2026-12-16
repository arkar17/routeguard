# RouteGuard: Weather-Aware Truck Routing

> - **Hosted app:** <https://routeguard-rhu7.onrender.com>
> - **Source:** <https://github.com/arkar17/routeguard>
> - **Walkthrough video (Loom):** pending
>
> **Hosted status (2026-12-16): live planning works end to end.**
> - **Routing:** real TomTom truck routes and location search.
> - **Weather:** real hourly forecasts from **WeatherAPI.com** at every checkpoint's ETA and across the 49-frame corridor.
> - **Why not Open-Meteo on the host:** its free API limits each IP address to 10,000 calls a day, and Render's shared outbound address is exhausted by other tenants. Open-Meteo remains the default when you run locally.
> - **Demo scenario:** still available, with clearly labelled simulated weather.
>
> **First visit may be slow:** the demo runs on Render's free instance, which spins down after 15 minutes without traffic. Render warns that the first request after that can be delayed by **50 seconds or more**; once awake, pages answer in well under a second.

## Release status

| Check | Result |
|---|---|
| Remote CI ([run 49766176366](https://github.com/arkar17/routeguard/actions/runs/49766176366), commit `08ca553`) | 336 backend tests, 13 Playwright browser journeys, frontend lint, typecheck and build: all passed |
| Hosted deployment | Render web service (Docker, free plan, Blueprint `render.yaml`), branch `main`. The served JS/CSS bundle hashes match a local build of the deployed commit |
| Hosted smoke test (2026-12-16) | 27 of 27 checks passed on the hosted demo: demo routes, recommendation vs fastest, cargo escalation, No Travel and Unknown, no eligible route, checkpoint popups, heatmap hours 0/24/48, risk/wind/rain/snow layers, playback and opacity, desktop 1440 px and mobile 390 px, map attribution, no console errors, no provider requests from the browser |
| Hosted live planning (G7.3, 2026-12-16: Chicago → Nashville, departing Dec 17 08:00 CST, 20,000 lb, 25 mi) | **Verified.** TomTom: 3 distinct truck routes (480, 446 and 518 mi), with 21, 19 and 22 checkpoints and increasing ETAs. WeatherAPI.com: complete forecasts for all 62 checkpoints (58 unique locations, 58 requests); every checkpoint was Low. Route A was recommended (tied exposure, shortest drive time), and an independent recomputation of the ranking matched. Corridor: 214 cells × 49 hourly frames with no Unknown cell-hours, 214 requests, 7.4 s on the server. The slider and the wind, rain and snow layers made no requests. No provider key reached the browser, and the Demo scenario still works |

## 1. Overview

RouteGuard compares up to three truck routes between two US locations. For each route it:
- places checkpoints along the route
- gives each checkpoint its own ETA
- reads the hourly forecast at that ETA
- applies wind, rain, snow and cargo-weight rules
- recommends the safest eligible route and explains why

A corridor weather map with a 0–48 h slider shows how conditions develop around the trip.

Built for the Spotter AI Full Stack Developer assessment.

## 2. The problem

The fastest truck route can be the most dangerous one tomorrow morning. Weather that matters is the weather **where the truck will be, when it gets there**, not the weather at the origin now. For example:
- a 48 mph crosswind is Severe for most loads
- the same wind is No Travel for a heavy load

RouteGuard evaluates each route at each checkpoint's arrival time and ranks the routes by weather exposure.

## 3. Screenshot

Screenshots are kept out of the repository (`artifacts/` is git-ignored). The dashboard has three columns:
- **Left:** the planner.
- **Centre:** the map, with the corridor heatmap and the 0–48 h timeline.
- **Right:** the route comparison and the recommendation.

The labelled **Demo scenario** button in the header shows every state without any provider account.

## 4. Core features

**Planning**
- Location search. Ambiguous names list every match; nothing is auto-selected.
- Origin-local departure time. The time zone is resolved from the origin, shown, and can be overridden.
- Up to three TomTom **truck** routes for a reference vehicle plus the cargo you enter.

**Risk along each route**
- Checkpoints every 10, 25 or 50 mi. Each has its own ETA, forecast, risk level and explanation.
- Exposure per route: miles at each risk level, worst level, average risk and coverage.
- Eligibility rules, and a recommended route with a plain-language reason. When no route qualifies, RouteGuard says **No recommended route**.

**Corridor forecast**
- A heatmap of combined risk, sustained wind, rainfall or snowfall at any hour from +0 to +48 h.
- It is independent of route risk: moving the slider never changes the recommendation.

**Demo and access**
- A clearly labelled **Demo scenario** that runs the same engine on synthetic data, with no provider calls.
- Responsive layout from 390 px phones to wide desktops, keyboard access, and risk always shown as text as well as colour.

## 5. Architecture

```
Browser (React SPA) ── same origin ──▶ Django (Gunicorn, WhiteNoise)
                                         ├─ /api/geocode          ─▶ TomTom Search (geocode)
                                         ├─ /api/trips/plan       ─▶ TomTom Routing (truck) ─▶ weather provider
                                         ├─ /api/weather/corridor ─▶ weather provider
                                         │     (Open-Meteo by default; WeatherAPI.com on the hosted app)
                                         ├─ /api/demo/*           (synthetic, no provider calls)
                                         └─ /, /assets/*          (the built React app)
```

- **Credentials:** the TomTom key exists only in the Django process. The browser never receives it, and no `VITE_` variable exists for it.
- **Pure domain logic:** `backend/routing/domain/` (checkpoints, ETAs, forecast matching, risk, ranking, corridor grid) has no I/O and is fully unit-tested.
- **Thin services:** `backend/routing/services/` holds the provider clients. They have timeouts, one retry, per-process quota budgets and a concurrency cap.
- **Frontend:** in production Django serves the Vite build, so a single service is deployed. In development the Vite dev server proxies `/api` to Django.

More detail is in [docs/architecture.md](docs/architecture.md).

## 6. Technology stack

| Layer | Stack |
|---|---|
| Backend | Python 3.13 (uv), Django 6.1, Django REST Framework, httpx, tzfpy, pytest, ruff |
| Frontend | React 19, TypeScript 6 (strict), Vite 8, Tailwind CSS 4, TanStack Query 5, MapLibre GL JS 6 (lazy-loaded) |
| Serving | Gunicorn (1 worker, threads), WhiteNoise (precompressed, immutable hashed assets), Django GZip for API JSON |
| Testing | pytest (no live calls), Playwright browser journeys (mocked providers), GitHub Actions |
| Providers | TomTom Routing API v1 (truck) and Geocoding; Open-Meteo or WeatherAPI.com hourly forecast; OpenFreeMap basemap |

## 7. Local installation

Prerequisites:
- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- Node.js 22 or later (developed on 24)
- A TomTom API key with Routing and Geocoding access. Only live planning needs it; the demo works without one.

```bash
git clone https://github.com/arkar17/routeguard.git && cd routeguard
cp backend/.env.example backend/.env      # then set TOMTOM_API_KEY in your editor
(cd backend && uv sync --locked)
(cd frontend && npm ci)
```

## 8. Environment variables

Every variable is listed, without values, in [`backend/.env.example`](backend/.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `TOMTOM_API_KEY` | — | Server-side only. Needed for live planning |
| `DJANGO_DEBUG` | `false` | `true` for local development |
| `DJANGO_SECRET_KEY` | — | Required when DEBUG is off: at least 32 random characters |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Explicit host names; `*` is refused in production. On Render, the service's own host is added from `RENDER_EXTERNAL_HOSTNAME` |
| `DJANGO_NUM_PROXIES` | `0` | Trusted proxies for client-IP throttling. 0 ignores `X-Forwarded-For`, so it cannot be spoofed |
| `DJANGO_SECURE_PROXY_SSL_HEADER`, `DJANGO_SECURE_SSL_REDIRECT` | `false` | HTTPS settings for running behind a TLS proxy |
| `ROUTEGUARD_LIVE_PROVIDERS` | `true` | `false` turns off live geocoding, routing and weather server-side; only the demo is served |
| `ROUTEGUARD_RATE_*` | 60, 10, 60, 6 per min | Per-client limits for geocode, plan, demo and corridor |
| `ROUTEGUARD_TOMTOM_*_PER_DAY` | route 300, geocode 80 | Server-wide daily TomTom budgets |
| `ROUTEGUARD_OPENMETEO_LOCATIONS_PER_*` | 400/min, 2,500/h, 5,000/day | Server-wide Open-Meteo location budgets |
| `ROUTEGUARD_WEATHER_PROVIDER` | `open_meteo` | `weatherapi` uses WeatherAPI.com (needs `WEATHERAPI_API_KEY`) |
| `WEATHERAPI_API_KEY` | — | Server-side only. Needed only with `ROUTEGUARD_WEATHER_PROVIDER=weatherapi` |
| `ROUTEGUARD_WEATHERAPI_REQUESTS_PER_*`, `ROUTEGUARD_WEATHERAPI_CONCURRENCY` | 600/min, 1,500/h, 3,000/day; 8 | WeatherAPI.com request budgets (one request per location) and parallel requests |
| `ROUTEGUARD_UPSTREAM_CONCURRENCY` | `4` | Maximum simultaneous calls to each provider |

### Local live mode

Live planning is on by default locally (`ROUTEGUARD_LIVE_PROVIDERS` defaults to `true`). To use it:
1. Put your TomTom key in `backend/.env` as `TOMTOM_API_KEY=…`. It stays on the server; the browser never sees it.
2. Leave `ROUTEGUARD_LIVE_PROVIDERS=true` (or unset).
3. Start the backend and frontend (§9, §10), search an origin and destination, and press **Analyze routes**.

Weather comes from Open-Meteo's free API, which needs no key. To use WeatherAPI.com instead (as the hosted app does), set `ROUTEGUARD_WEATHER_PROVIDER=weatherapi` and `WEATHERAPI_API_KEY` in `backend/.env`. Without a TomTom key, only the Demo scenario works.

## 9. Start the backend

```bash
cd backend
DJANGO_DEBUG=true uv run python manage.py runserver      # http://127.0.0.1:8000
```

## 10. Start the frontend

```bash
cd frontend
npm run dev        # http://localhost:5173, proxies /api to Django
```

The header shows **API online** when Django is reachable.

## 11. Automated tests

```bash
cd backend && uv run pytest && uv run ruff check . && uv run ruff format --check .
cd frontend && npm run lint && npm run typecheck && npm run build && npm run test:e2e
```

- **Provider calls:** no test calls TomTom, Open-Meteo or WeatherAPI.com. The backend tests never load the real keys, and the browser tests mock the live endpoints and blank the key.
- **Browsers:**
  - Locally, the browser tests use the installed Google Chrome.
  - CI installs Playwright's Chromium with software WebGL and uses a local blank basemap (`E2E_OFFLINE_BASEMAP=1`), so it needs no external tile service.
- **Outputs:** test output and screenshots go to the git-ignored `artifacts/` folder.

## 12. Production build

The app runs as one service: Django serves the API and the React build from the same origin.

```bash
docker build -t routeguard .
docker run -p 8080:10000 -e TOMTOM_API_KEY -e DJANGO_SECRET_KEY -e DJANGO_ALLOWED_HOSTS=localhost routeguard
```

Or run without Docker:

```bash
./scripts/build-production.sh
cd backend && DJANGO_DEBUG=false DJANGO_SECRET_KEY=… DJANGO_ALLOWED_HOSTS=localhost \
  uv run --no-dev gunicorn --config gunicorn.conf.py config.wsgi:application
```

Render settings, caching and the pre-launch checklist are in [docs/deployment.md](docs/deployment.md).

## 13. Weather risk methodology

These are the assessment's thresholds. They are compared exactly on unrounded values, with no rounding tolerance.

| Level | Sustained wind (mph) | Rain (in/h) | Snow (in/h) |
|---|---|---|---|
| Low | < 25 | < 0.10 | < 0.5 |
| Moderate | 25 – < 35 | 0.10 – < 0.25 | 0.5 – < 1.0 |
| High | 35 – < 45 | 0.25 – < 0.50 | 1.0 – < 2.0 |
| Severe | 45 – < 55 | 0.50 – 1.00 | 2.0 – 3.0 |
| No Travel | ≥ 55 | > 1.00 | > 3.0 |

- **Checkpoint risk:** the worst of wind, rain and snow, after the cargo rules below.
- **Missing weather:** checkpoint risk is **Unknown, never Low**.
- **Gusts:** shown, but not classified.
- **Units:** native units are converted exactly (1.609344 km/h per mph, 25.4 mm and 2.54 cm per inch).

## 14. Cargo escalation rules

The rules use the **cargo** weight you enter, not the gross vehicle weight, and both comparisons are strict.

- Wind 45 – < 55 mph with cargo **over 30,000 lb**: **No Travel**. Wind alone would be Severe.
- Wind 35 – < 45 mph with cargo **over 40,000 lb**: **Severe**. Wind alone would be High.
- Wind ≥ 55 mph is No Travel for every load.

## 15. Recommendation algorithm

1. **Eligibility.** A route is eligible only if all of these hold:
   - TomTom confirmed truck compatibility.
   - The vehicle is within the 80,000 lb gross limit.
   - The ETAs are exact.
   - Weather is complete.
   - It has no No Travel checkpoint.
2. **Ranking.** Eligible routes are ranked by, in order:
   1. fewest Severe miles
   2. fewest High miles
   3. lowest distance-weighted average risk
   4. shortest drive time
   5. provider order
3. **Explanation.** The UI shows the deciding criterion in plain language. If no route qualifies, the result is **No recommended route**, with each route's reason. "Recommended" does not mean risk-free.

*Engineering decision:* the eligibility safeguards beyond the employer's rules (exact ETAs, complete weather, truck compatibility, overweight loads) are RouteGuard's own conservative choices, not assessment requirements. See D-23 in [docs/decisions.md](docs/decisions.md).

## 16. Checkpoint sampling

- **Placement:**
  - Checkpoints are placed every 10, 25 or 50 mi of TomTom's route distance.
  - The destination is always included.
  - Positions are interpolated along the route geometry and reconciled to TomTom's reported length.
- **Exposure miles:** each checkpoint represents the segment that ends at it, so exposure miles add up to the route distance.
- **ETAs:** taken from TomTom's traffic-aware cumulative progress points. The destination ETA equals TomTom's arrival time. Driver rest breaks are not modelled.

## 17. Forecast timestamp semantics

- **Departure:** entered in the origin's local time. Nonexistent or ambiguous DST times are rejected, never shifted.
- **Internal clock:** everything is UTC. The display uses the trip's time zone, not the browser's.
- **Wind:** interpolated between the hourly values either side of the ETA.
- **Rain and snow:** taken from the hourly accumulation interval that **contains** the ETA. Open-Meteo labels an accumulation by the **end** of its hour.
- **WeatherAPI.com mapping** (verified against live responses):
  - `wind_mph` gives the hourly wind and `gust_mph` the gust.
  - `precip_mm` is **total** precipitation, including snow water equivalent. RouteGuard uses it as rainfall, which is an upper bound: liquid rain alone is not provided, so rain risk is never understated.
  - `snow_cm` is the snow depth for the hour.
  - The provider does not document whether an hour is labelled by its start or its end, so each interval takes the larger of the two candidate hours.
- **Coverage:** ETAs outside the forecast window are Unknown.

## 18. Corridor heatmap methodology

- **Grid:**
  - A global square grid of 25 km cells. It grows to at most 120 km for long trips, so a corridor stays at or below 300 cells.
  - Cells within 1.5 cells of any route are kept.
- **Data:** each cell is one model forecast point, not a roadside reading. Missing data is grey and hatched, never Low.
- **Timeline:**
  - Hour 0 is the current UTC hour when the corridor loaded, and the view runs 49 hourly frames to +48 h.
  - Moving the slider recolours cells locally; it makes no requests and never changes route results.
- **Geometry:** the browser thins each route to at most 2,000 points for this request only. The map, checkpoints and risk always use the full TomTom geometry. The server rejects routes over 5,000 points or bodies over 600 KB.

## 19. Demonstration mode

- **Same engine:** `GET /api/demo/scenario` runs original synthetic routes and weather through the **same** engine as live planning. Its scenarios are:
  - a cargo escalation
  - an ineligible route
  - a "no recommended route" case
- **No provider calls:** the demo calls no routing or weather provider.
- **Corridor storm:**
  - A simulated storm band crosses the corridor on a 30-hour cycle, so hours 0, 24 and 48 look different.
  - It stays clear of the trip window, so the demo's route risks never change.
- **Labelling:** every view is labelled **"Simulated Data — Demonstration Only"**.
- **Never a fallback:** demo data is never used in place of failed live planning.

## 20. Engineering decisions

The full list is in [docs/decisions.md](docs/decisions.md). The main ones:
- **Domain logic:** pure and tested in isolation from the provider clients.
- **Missing data:** shown as Unknown, never Low.
- **Ranking:** lexicographic, so a mile of Severe weather can never be traded for time saved.
- **Two forecast questions:** the corridor view and route risk are separate and never mix.
- **Quota safeguards:**
  - per-client throttles
  - server-wide provider budgets enforced before any request
  - a cap of 4 concurrent calls per provider
  - one Gunicorn worker, so the in-process budgets cover the whole app
- **Deployment:** a single service; Django serves the SPA, which avoids CORS and a second host.

## 21. Known limitations

- **Decision support, not a guarantee.**
  - Forecasts are uncertain.
  - Checkpoints every 10–50 mi can miss localised hazards.
  - Truck compatibility reflects TomTom's restriction data, not legal compliance.
- **The 48-hour horizon.** The corridor covers 48 h. Live route weather covers Open-Meteo's forecast range, or WeatherAPI.com's free 3-day forecast (72 hours from local midnight), so departures more than about 2 days ahead show Unknown on the hosted app.
- **Budgets are per process.** Rate limits and budgets are not distributed. They reset on restart, and multiple workers or instances would each have their own.
- **Provider permissions for public hosting are not fully confirmed.** See [docs/provider-terms.md](docs/provider-terms.md):
  - The TomTom key is labelled Evaluation.
  - Whether a recruitment demo counts as non-commercial use of Open-Meteo is unconfirmed.
- **Hosted weather uses WeatherAPI.com's free plan:**
  - 100,000 calls a month, one per forecast location; a Chicago → Nashville trip with its corridor uses about 270.
  - Repeat requests within 15 minutes are served from cache.
  - Rainfall is total precipitation, as described in §17.
  - Details: [docs/deployment.md](docs/deployment.md#hosted-live-mode-g71).
- **Free hosting cold start:** Render's free instance spins down after 15 minutes without traffic, and Render warns that the next request can be delayed by 50 seconds or more. A cold start was not captured in G7 testing (the instance was still awake after 18 idle minutes); warm requests took about 0.25 s (most of it network round trip to Render's Oregon region). An open RouteGuard tab polls `/api/health` every 30 s, so the instance stays awake only while someone has the page open.
- **The free instance is small:** 0.1 CPU and 512 MB.

## 22. Provider attribution

- Routing and geocoding © TomTom.
- Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0), when Open-Meteo is the selected provider.
- Hosted weather: Powered by [WeatherAPI.com](https://www.weatherapi.com/).
- Basemap: OpenFreeMap © OpenMapTiles, data © OpenStreetMap contributors.
- Time zones: tzfpy (MIT); boundary data © timezone-boundary-builder contributors (ODbL).
