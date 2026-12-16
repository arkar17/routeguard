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

- **Configuration:**
  - The Blueprint sets `ROUTEGUARD_LIVE_PROVIDERS=true` and `ROUTEGUARD_WEATHER_PROVIDER=weatherapi`.
  - `TOMTOM_API_KEY` and `WEATHERAPI_API_KEY` are declared with `sync: false`: their values live only in the Render Dashboard, and Blueprint syncs never overwrite them.
  - Budgets, throttles, concurrency caps, the single worker and the free instance are unchanged.
- **Adding or rotating a key:**
  1. Render Dashboard → service **routeguard** → **Environment** → **Add Environment Variable** (`TOMTOM_API_KEY` or `WEATHERAPI_API_KEY`).
  2. **Save, rebuild, and deploy**.
  3. Never put a value in `render.yaml`, `.env.example` or a commit.
- **Switching back to synthetic-only:** set `ROUTEGUARD_LIVE_PROVIDERS` to `"false"` and redeploy. Live endpoints then answer `503 live_disabled` before any throttle or provider work, and the provider clients refuse to send.
- **Verified on the host (G7.3, 2026-12-16; Chicago, IL → Nashville, TN; departing Dec 17 08:00 CST; 20,000 lb; 25 mi):**
  - **TomTom:** geocoding returned 5 results per search; one routing request returned 3 distinct routes (480, 446 and 518 mi) with 21, 19 and 22 checkpoints and increasing ETAs.
  - **Weather:** WeatherAPI.com forecasts were complete for all 62 checkpoints (58 unique locations, 58 requests). All were Low.
  - **Recommendation:** Route A (tied exposure; shortest drive time decides). An independent recomputation of eligibility and ranking matched.
  - **Corridor:** 214 cells × 49 hourly frames, no Unknown cell-hours, 214 requests. Server time 7.4 s (6.6 s fetching). A cache-cold 114-cell corridor took 3.6 s to fetch.
  - **Plan:** about 5.9 s from click to results (TomTom routing about 3 s).
  - **Timeline:** moving the slider and switching the wind, rain and snow layers made no requests.
  - **Browser:** contacted only this host and the basemap, and received no provider key. No console errors. The Demo scenario still works.
- **Why WeatherAPI.com on the host:** Open-Meteo's free API allows 10,000 calls per day per IP address. A one-off diagnostic from the Render service (G7.2, since removed) got HTTP 429 *"Daily API request limit exceeded"* with 0 remaining for a single location, because Render's shared outbound address is used by other tenants. Open-Meteo stays the default for local runs.
- **WeatherAPI.com free plan (verified with live responses):**
  - 100,000 calls a month; one request per location; `days=3` gives 72 hourly records from local midnight, so at least 49 hours from now are always covered.
  - Field meanings and the RouteGuard mapping are in the README (§17). Rainfall is total precipitation, an upper bound.
  - Errors: 401 code 2006 (invalid key), 403 code 2007 (monthly quota), 400 code 1006 (no location).
  - The burst limit header (`x-ratelimit-limit: 100`) recovered within seconds; 8 parallel requests ran at about 44 per second without refusals.
  - The account was still on WeatherAPI.com's free trial during G7.3 (a 14-day request also succeeded). RouteGuard requests only `days=3`, the free-plan limit.
- **Request handling:**
  - Unique locations only, up to 8 in parallel, with a 15-minute in-process cache.
  - Budgets: 600 per minute, 1,500 per hour and 3,000 per day, all requests reserved before the first is sent.
  - One retry for timeouts and 5xx.
  - A 429 or monthly-quota refusal pauses the provider until `Retry-After` (60 s, or 1 h for the quota, if absent).
  - Open-Meteo: batches run one at a time, with the same cooldown after a 429.
  - Neither key is ever logged.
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

1. **Weather quota:** WeatherAPI.com's free plan allows 100,000 calls a month (a trip with its corridor uses about 270). Watch usage in the WeatherAPI.com dashboard; RouteGuard's daily budget of 3,000 keeps a month within the plan.
2. **Client IP.** `DJANGO_NUM_PROXIES` stays 0, so throttling keys on the connecting address and a forged `X-Forwarded-For` cannot bypass it. Render's proxy hop count is not documented. With 0, all visitors may share one throttle bucket (10 plans per minute in total): safe, but it may throttle sooner. Inspect the received `X-Forwarded-For` before considering `DJANGO_NUM_PROXIES=1`.
3. **Provider permissions:** the open questions in [provider-terms.md](provider-terms.md) are unanswered. No concrete prohibition was found.

HTTP to HTTPS is already redirected at Render's edge; `DJANGO_SECURE_SSL_REDIRECT` stays optional.

## Monitoring and limits

- **Logs** (`stdout`) record request paths and timings. Provider URLs are logged without the key.
- **Budget exhaustion:**
  - TomTom: answers `503 provider_budget_exhausted`, with a message pointing to the Demo scenario.
  - Open-Meteo: marks the weather unavailable, with no recommendation, and the reason is stated.
- **Restarts and redeploys** reset the in-process budgets.
