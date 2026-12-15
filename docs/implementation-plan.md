# RouteGuard — Implementation Plan (16 h budget)

## Environment baseline (G0 audit, 2026-12-15)

| Tool | Version / status |
|------|------------------|
| Python | 3.14.6 (Homebrew). 3.13.18 and 3.12.16 available through uv |
| uv | 0.13.6 |
| Node | 24.18.0 |
| npm | 11.16.0 |
| pnpm | 12.29.0 |
| git | 2.54.0 |
| Project directory | Empty and **not a git repository** |
| Credentials | HERE dropped (payment details required). TomTom Evaluation key obtained; `backend/.env` prepared in G0.1-A, value inserted manually by the user |

Target: Python 3.13 via uv (Django 6.1.4 supports 3.12–3.14), npm, Vite + React + TS, `maplibre-gl@^6.22`.

## Gates

| Gate | Scope | Exit criteria | Hours |
|------|-------|---------------|-------|
| **G0** | Requirements, feasibility, docs | This document set. Approvals on D-3, D-5, D-16 | done |
| **G0.1-A** Secure env prep | `.gitignore`, `backend/.env` (empty), `.env.example`, provider docs → TomTom | Secrets ignored, verified in an isolated repo | done |
| **G0.1-B** TomTom live verification | 6 live requests. Truck routing v1 with 3 distinct routes, cumulative progress, geocoding ambiguity | D-2, D-3 and D-4 confirmed | done |
| **G1** Foundation | `git init`. uv Django project, env settings, DRF, `/api/health`, tests. Vite React-TS with Tailwind, TanStack Query, MapLibre on OpenFreeMap, app shell, typed API client, dev proxy. ESLint and CI | Both apps run. The health check works through the proxy. Lint, typecheck, build and tests pass | done |
| **G2** Routing | Geocode and plan endpoints, checkpoint/ETA engine, search UI, route list, map layers. Remediations R-01 to R-05 | Live Chicago → Nashville: 3 distinct truck routes, exact endpoint reconciliation. 84 tests pass | done |
| **G3** Weather and risk | Open-Meteo client (POST, chunking, cache). Hour matching. Risk engine, aggregation and recommender. Boundary test table | The plan endpoint returns full risk and a recommendation. Every boundary test passes. A recorded-fixture test covers a No Travel route | 3.0 |
| **G4** Core UI | Trip form with ambiguity picker. Route and checkpoint layers. Route list and summary. Popups, selection, legend, attribution, error states | End-to-end flow works in the browser against live APIs | 3.5 |
| **G5** Corridor heatmap | Corridor grid service and endpoint. Cell layer. 49-frame slider using feature-state. Variable toggle | Slider scrubs at ≥ 50 fps with no network activity. Labels distinguish ETA risk from hourly weather | 2.5 |
| **G6** Hardening and docs | Edge cases (short routes, all routes ineligible, partial weather). README with setup, assumptions and limitations. Walkthrough script. Final review | Clean-clone setup works from the README | 1.5 |
| Buffer | Unknowns (TomTom response quirks, MapLibre worker setup in Vite). 0.5 h reserved for G0.1-B | — | 1.0 |
| **Total** | | | **16.0** |

Schedule across the 4 days:

| Day | Gates |
|-----|-------|
| Day 1 | G0–G1 (done) + G2 |
| Day 2 | G3 + start G4 |
| Day 3 | Finish G4 + G5 |
| Day 4 | G6 + buffer |

## Order of risk reduction

1. TomTom live verification (G0.1-B) comes before G2. It is the only unverified dependency, and its response shapes (legs, instruction offsets, time zones) drive D-4.
2. Domain logic is test-first in G3. It carries 40% of the grade and is cheap to test.
3. Heatmap performance gets its own gate, G5, so it isn't squeezed by form polish.

## Explicitly not doing

- Auth, accounts, admin, payments, or a database.
- Hours-of-service modelling, Docker for development, CI pipelines beyond local scripts, and binary frame encoding. Any of these can come later if there is time.
- Mock providers at runtime.

## Time log (measured agent wall-clock, 2026-12-15)

| Gate | Clock | Approx. duration |
|------|-------|------------------|
| G0 | 11:33–11:42 | ~10 min |
| G0.1-A | 12:14–12:16 | ~2 min |
| G0.1-B + G1 | 12:20–12:29 | ~9 min (shell timer) |
| G2 | 14:07–14:21 (local) | ~14 min (shell timer), including live E2E and the R-04 fix |
| G3 | 14:32–14:46 (local) | ~14 min (shell timer), including live weather E2E and docs |
| G4 | 14:53–15:09 (local) | ~16 min (shell timer, to the docs commit), including browser tests, screenshots and one live regression |
| G5 | 15:28–15:51 (local) | ~22 min (shell timer, to the docs commit), including one live corridor verification and headed screenshots |
| G6 | 16:02–16:20 (local) | ~18 min (transcript timestamps, to the docs commit), including the production container smoke test and one live regression |
| **Measured agent total** | | **~105 min** |

- Clock times for G2–G5 are taken from the shell-timer start stamps. Earlier rows were logged by hand and only their durations should be relied on.
- Correction: the G2 entry stated "about 15.2 h remaining", which counted part of G0 twice. Summing the rows above gives about 87 min of measured agent time.
- **Not measured:** the user's own time (account sign-up, key handling, reading briefs, reviews). It is unknown, so the remaining budget is **at most about 14.6 h** (16 h − 87 min), minus that unmeasured time. It is not an exact figure.
- **Remaining:** at most about 14.2 h (16 h − ~105 min), minus the user's unmeasured time.
- **Still to do:** G7 deployment, publishing the repository, the G8 Loom recording and submission.

