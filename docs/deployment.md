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
| `/` | `index.html`, `Cache-Control: no-cache` (always revalidated, so a deploy shows up immediately) |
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

## Hosted mode: synthetic demo only (G7)

- **Why:** permission to use TomTom and Open-Meteo for a public recruitment demo is not yet confirmed ([provider-terms.md](provider-terms.md)).
- **How:** the Blueprint sets `ROUTEGUARD_LIVE_PROVIDERS=false`, and Render holds no TomTom key.
- **Enforcement (fail-closed):**
  - `/api/geocode`, `/api/trips/plan` and `/api/weather/corridor` answer `503 live_disabled` before any throttle or provider work.
  - The TomTom and Open-Meteo clients also refuse to send.
  - Tests: `routing/tests/test_live_mode.py` and the G7 browser test.
- **What still works:**
  - The UI explains the restriction and offers the labelled Demo scenario.
  - The demo runs the real risk engine on simulated data.
- **Enable live later:**
  1. Confirm the provider permissions.
  2. Set `ROUTEGUARD_LIVE_PROVIDERS=true` and add `TOMTOM_API_KEY` as a secret in the Render Dashboard.
  3. Redeploy.
- **Local development:** live planning stays enabled by default.

## Render (`render.yaml`)

- **Fields used:** only fields documented in the Render Blueprint spec: `type`, `name`, `runtime: docker`, `plan`, `region`, `dockerfilePath`, `healthCheckPath` and `envVars` (with `sync: false` / `generateValue: true`).
- **Secrets:** none are in the file.
  - `DJANGO_SECRET_KEY` uses `generateValue: true`. Render documents this as a random, base64-encoded 256-bit value, which passes the app's 32-character minimum.
  - `TOMTOM_API_KEY` is not configured while live mode is off.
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

### Before going live (G7 checklist)

1. Resolve the provider-permission questions in [provider-terms.md](provider-terms.md).
2. **Client IP.** `DJANGO_NUM_PROXIES` defaults to 0, so throttling keys on the connecting address and cannot be bypassed with a forged `X-Forwarded-For`. Render's proxy hop count is not documented on the pages reviewed:
   - Deploy once.
   - Inspect the `X-Forwarded-For` the app receives.
   - Only then consider `DJANGO_NUM_PROXIES=1`.
   - Note: with 0, every client may share the proxy's address and therefore one throttle bucket. That is safe, but it may throttle sooner.
3. Optionally enable `DJANGO_SECURE_SSL_REDIRECT=true`. The Blueprint already sets `DJANGO_SECURE_PROXY_SSL_HEADER=true`.
4. Expect free-tier behaviour:
   - Render documents that free services spin down after about 15 min idle and take about a minute to start.
   - Current limits and timeouts were **not** verified in G6.

## Monitoring and limits

- **Logs** (`stdout`) record request paths and timings. Provider URLs are logged without the key.
- **Budget exhaustion:**
  - TomTom: answers `503 provider_budget_exhausted`, with a message pointing to the Demo scenario.
  - Open-Meteo: marks the weather unavailable, with no recommendation, and the reason is stated.
- **Restarts and redeploys** reset the in-process budgets.
