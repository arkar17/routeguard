# Deployment

## Shape

- **One web service:** a Docker image, built by the `Dockerfile`:
  1. a Node stage runs `npm ci` and `vite build`
  2. a Python 3.13 stage runs `uv sync --locked --no-dev`
  3. the built `frontend/dist` is copied in, and `whitenoise.compress` writes `.gz` copies
- **Run as:** a non-root user. The command is `gunicorn --config gunicorn.conf.py config.wsgi:application`, binding `0.0.0.0:$PORT` (default 10000).
- **One worker with 8 threads:**
  - The per-client throttles and provider budgets are in-process.
  - More workers or instances would each get their **own** budgets and multiply the allowance.
  - Keep `workers = 1` unless a shared store is added.
- **Same origin:** Django serves `/api/*` and the React build, so no CORS configuration is needed.

## HTTP behaviour (verified locally in G6, see the G6 report)

| Path | Behaviour |
|---|---|
| `/` | `index.html`, `Cache-Control: no-cache` (always revalidated, so a deploy shows up immediately) and `X-Frame-Options: DENY` (added in G7: WhiteNoise answers before Django's clickjacking middleware) |
| `/assets/*-<hash>.js|css` | `max-age=315360000, public, immutable`; gzip when accepted (`Vary: Accept-Encoding`) |
| `/assets/<missing>` | 404 (never the HTML app) |
| `/api/<unknown>` | JSON 404 `{"code":"not_found",…}` |
| `/api/*` JSON | gzip when accepted (Django GZipMiddleware) |
| `/api/health` | 200 with no provider calls. Exempt from the HTTPS redirect so platform health checks work |
| Wrong `Host` | 400 (`ALLOWED_HOSTS`) |

## Startup safety

When `DJANGO_DEBUG=false`, the app refuses to start if any of these holds:
- `DJANGO_SECRET_KEY` is missing.
- `DJANGO_SECRET_KEY` is shorter than 32 characters.
- `DJANGO_ALLOWED_HOSTS` contains `*`.

## Hosted live mode (G7.1)

- **Configuration:** the Blueprint sets `ROUTEGUARD_LIVE_PROVIDERS=true`. `TOMTOM_API_KEY` is declared with `sync: false`, so its value lives only in the Render Dashboard and Blueprint syncs never overwrite it. Budgets, throttles, the concurrency cap, the single worker and the free instance are unchanged.
- **Adding or rotating the key:** Render Dashboard → service **routeguard** → **Environment** → **Add Environment Variable** (`TOMTOM_API_KEY`), then **Save, rebuild, and deploy**. Never put the value in `render.yaml`, `.env.example` or a commit.
- **Switching back to synthetic-only:** set `ROUTEGUARD_LIVE_PROVIDERS` to `"false"` and redeploy. Live endpoints then answer `503 live_disabled` before any throttle or provider work, the TomTom and Open-Meteo clients refuse to send, and the UI offers the labelled Demo scenario (tests: `routing/tests/test_live_mode.py` and the G7 browser test).
- **Verified on the host (2026-12-16, Chicago, IL → Nashville, TN, 20,000 lb, 25 mi):**
  - TomTom geocoding: 5 results per search; the user chooses.
  - TomTom truck routing: one request, 3 distinct routes (480, 446 and 518 mi), plan answered in about 3.9 s.
  - Checkpoints: 21, 19 and 22 every 25 mi, with ETAs increasing to TomTom's arrival time.
  - The browser contacted only this host and the basemap; no response contains a provider key or TomTom URL.
  - The Demo scenario still works.
- **Blocked on the host: Open-Meteo weather (root cause confirmed in G7.2).**
  - A one-off, token-gated diagnostic (since removed) sent one single-location request from the Render service: HTTP 429 in 89 ms, reason *"Daily API request limit exceeded. Please try again tomorrow."*, `Retry-After: 53282`, `x-ratelimit-limit: 10000`, `x-ratelimit-window: 86400`, `x-ratelimit-remaining: 0`.
  - Open-Meteo's free API allows 10,000 calls per day **per IP address** (each location costs about 1 call; `x-ratelimit-cost` was 2.0 for 2 locations). Render's free services share outbound addresses, and RouteGuard's own use that day was far below 10,000, so other tenants exhausted the address. The same requests return 200 from other networks.
  - It resets daily at 00:00 UTC, but because the address is shared it can be exhausted again on any day.
  - The app fails safe: checkpoints are Unknown (never Low), no route is recommended, and the corridor reports the rate limit.
- **Request handling (G7.2):**
  - Batches of up to 100 locations run one at a time. Only the 5 required hourly variables and the hours the trip or the 49-frame corridor need are requested, and identical checkpoint locations are requested once.
  - After a 429 with a long or missing `Retry-After`, the server sends no further Open-Meteo request (remaining batches, later trips or the corridor) until `Retry-After` has passed (60 s if absent, at most 24 h). Requests refused this way spend no budget.
  - The log line `open-meteo refused: <reason>` records the provider's reason.
- **Free alternatives checked:**
  - NWS (api.weather.gov) gives rain and snow only as 6-hour totals, so hourly in/h rates would have to be invented. It does not qualify.
  - MET Norway Locationforecast documents no separate snowfall amount (not re-tested). It does not qualify.
  - Other options need either a provider account with a key (not tested) or forecasts fetched from each visitor's browser (an architecture change).
- **Provider terms:** a brief check found no concrete restriction against a personal recruitment demo. The open questions in [provider-terms.md](provider-terms.md) remain unanswered, not prohibitions.

## Render (`render.yaml`)

- **Fields used:** only fields documented in the Render Blueprint spec: `type`, `name`, `runtime: docker`, `plan`, `region`, `dockerfilePath`, `healthCheckPath` and `envVars` (with `sync: false` / `generateValue: true`).
- **Secrets:** none are in the file.
  - `DJANGO_SECRET_KEY` uses `generateValue: true`. Render documents this as a random, base64-encoded 256-bit value, which passes the app's 32-character minimum.
  - `TOMTOM_API_KEY` is declared with `sync: false`; its value is set only in the Dashboard.
- **Host name:** the service's `onrender.com` host comes from Render's documented `RENDER_EXTERNAL_HOSTNAME` variable and is added to `ALLOWED_HOSTS` automatically. Render's health checks send that host. `DJANGO_ALLOWED_HOSTS` is needed only for a custom domain.
- **Render facts verified on 2026-12-15:**

  | Topic | What Render documents |
  |---|---|
  | Free instance | 0.1 CPU and 512 MB |
  | Idle spin-down | After 15 min idle; about 1 min to start again |
  | Free hours | 750 per workspace per month |
  | Restarts | May happen at any time |
  | Port | `PORT` defaults to 10000; the app binds `0.0.0.0` |
  | Health checks | HTTP 2xx/3xx within 5 s. A deploy switches traffic only once health checks pass, or is cancelled after 15 min |
  | TLS | Terminated at Render's load balancer |
  | `X-Forwarded-For` | Behaviour not documented |

### Hosted verification (G7, 2026-12-16)

Service `routeguard` at <https://routeguard-rhu7.onrender.com> (Docker, free plan, Oregon, Blueprint-managed, auto-deploy from `main`).

- **Revision:** Render reported commit `ee7c9f4` live. The served bundle hashes (`index-SGZE6YX2.js`, `index-Ct__TGLp.css`, `MapWorkspace-DEVvNgeq.js`, `MapWorkspace-Do8bDHir.css`) match a local build of that commit.
- **HTTP:** HTTP redirects to HTTPS (301, at Render's edge). Every row of the table above behaved as described. Unknown hosts are refused at the edge (403). `/.env`, `/.git/config` and `/admin/` return 404. No traceback or key appears in any response or bundle.
- **Headers:** `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `Cross-Origin-Opener-Policy: same-origin`. API responses carried `X-Frame-Options: DENY`; `index.html` did not, which the G7 fix above corrects. Not set: HSTS and a Content-Security-Policy (left as hardening options).
- **Live endpoints:** `/api/geocode`, `/api/trips/plan` and `/api/weather/corridor` answer `503 live_disabled` in about 0.25 s, the same as a no-op request; `/api/capabilities` reports `{"live_planning": false}`. The browser made no TomTom or Open-Meteo requests.
- **Performance (measured from Southeast Asia; about 0.25 s is network round trip):**

  | Path | gzip bytes | uncompressed | median TTFB (10 warm requests) |
  |---|---|---|---|
  | `/` | 354 | 569 | 253 ms |
  | `/api/health` | 42 | 42 | 249 ms |
  | `/api/demo/scenario` | 17,038 | 81,343 | 269 ms |
  | `/api/demo/corridor` | 12,524 | 225,691 | 1,263 ms (server compute on 0.1 CPU) |
  | `/assets/index-*.js` | 92,566 | 301,832 | 249 ms |
  | `/assets/MapWorkspace-*.js` (lazy map) | 301,034 | 1,107,975 | 253 ms |

  Cold start: not captured. After 18 minutes without test traffic the first request still answered in 0.35 s, so the instance had not spun down (other visitors or an open tab may have kept it awake). Render's official warning applies: free instances spin down after 15 minutes idle, and Render warns that a free instance's first request after spin-down can take 50 seconds or more. The instance was not upgraded and no keep-alive was added.

### Remaining live-mode items

1. **Hosted weather:** Open-Meteo's daily per-IP limit on Render's shared outbound address (see [Hosted live mode](#hosted-live-mode-g71)). Re-run the hosted Chicago → Nashville trip after 00:00 UTC, or choose a remedy.
2. **Client IP.** `DJANGO_NUM_PROXIES` stays 0, so throttling keys on the connecting address and a forged `X-Forwarded-For` cannot bypass it. Render's proxy hop count is not documented. With 0, all visitors may share one throttle bucket (10 plans per minute in total): safe, but it may throttle sooner. Inspect the received `X-Forwarded-For` before considering `DJANGO_NUM_PROXIES=1`.
3. **Provider permissions:** the open questions in [provider-terms.md](provider-terms.md) are unanswered. No concrete prohibition was found.

HTTP to HTTPS is already redirected at Render's edge; `DJANGO_SECURE_SSL_REDIRECT` stays optional.

## Monitoring and limits

- **Logs** (`stdout`) record request paths and timings. Provider URLs are logged without the key.
- **Budget exhaustion:**
  - TomTom: answers `503 provider_budget_exhausted`, with a message pointing to the Demo scenario.
  - Open-Meteo: marks the weather unavailable, with no recommendation, and the reason is stated.
- **Restarts and redeploys** reset the in-process budgets.
