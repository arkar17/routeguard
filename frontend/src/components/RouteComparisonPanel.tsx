import { ApiError } from '../services/apiClient'
import type { PlannedRoute, PlanResponse, RiskCategory, RouteRiskSummary } from '../types/api'
import { formatDuration, formatInZone, formatMiles } from '../utils/format'
import { RISK_ORDER, RISK_STYLE } from '../utils/riskStyle'
import { routeColor } from '../utils/routeStyle'
import { Panel } from './Panel'

interface RouteComparisonPanelProps {
  plan: PlanResponse | null
  isPlanning: boolean
  error: unknown
  onRetry: () => void
  selectedRouteId: string | null
  onSelectRoute: (routeId: string) => void
}

function errorCopy(error: unknown): { title: string; body: string; retry: boolean } {
  if (!(error instanceof ApiError)) {
    return { title: 'Planning failed', body: 'An unexpected error occurred.', retry: true }
  }
  switch (error.code) {
    case 'no_route':
      return { title: 'No truck route found', body: error.message, retry: false }
    case 'validation_error':
      return { title: 'Check the trip details', body: describeValidation(error), retry: false }
    case 'provider_rate_limited':
    case 'rate_limited':
      return {
        title: 'Request limit reached',
        body: `${error.message}${error.retryAfterSeconds ? ` Retry in ~${error.retryAfterSeconds}s.` : ''}`,
        retry: true,
      }
    case 'provider_auth_failed':
      return {
        title: 'Routing provider refused the request',
        body: 'The routing allowance (quota) may be used up, or the server credentials need attention. Try again later.',
        retry: true,
      }
    case 'provider_timeout':
    case 'provider_unavailable':
    case 'provider_invalid_response':
    case 'provider_rejected_request':
      return { title: 'Routing provider unavailable', body: error.message, retry: true }
    case 'backend_unreachable':
    case 'client_timeout':
      return { title: 'RouteGuard API unavailable', body: error.message, retry: true }
    default:
      return { title: 'Planning failed', body: error.message, retry: true }
  }
}

function describeValidation(error: ApiError): string {
  const messages = Object.values(error.details ?? {})
    .flatMap((v) => (Array.isArray(v) ? v : typeof v === 'object' && v ? Object.values(v) : [v]))
    .flat()
    .map(String)
  return messages.length ? messages.join(' ') : error.message
}

const COMPAT_LABEL: Record<PlannedRoute['truck_compatibility'], string> = {
  compatible: 'Truck-routable',
  incompatible_sections: 'Not fully truck-routable',
  unknown: 'Truck compatibility unknown',
}

const WEATHER_STATUS: Record<PlanResponse['weather_status'], { text: string; tone: 'ok' | 'warn' | 'bad' }> = {
  complete: { text: 'Forecast analysed at every checkpoint ETA', tone: 'ok' },
  partial: { text: 'Weather incomplete: some checkpoints are Unknown', tone: 'warn' },
  unavailable: { text: 'Weather unavailable: risk is Unknown; routes shown without it', tone: 'bad' },
  not_requested: { text: 'Weather not analysed', tone: 'warn' },
}

const TONE = { ok: 'text-muted', warn: 'text-amber-800', bad: 'text-rose-700' }

export function RiskBadge({ level, prefix }: { level: RiskCategory | null; prefix?: string }) {
  const style = RISK_STYLE[level ?? 'unknown']
  return (
    <span className="chip ring-1 ring-inset ring-black/5" style={{ background: style.tint, color: style.ink }}>
      <span className="size-2 rounded-full" style={{ background: style.color }} aria-hidden />
      {prefix}
      {style.label}
    </span>
  )
}

/** Stacked bar of exposure miles. Widths use the exact distances; the text list repeats them. */
function ExposureBar({ summary, totalM, routeName }: { summary: RouteRiskSummary; totalM: number; routeName: string }) {
  const present = RISK_ORDER.filter((c) => summary.distance_m[c] > 0)
  const text = present.map((c) => `${RISK_STYLE[c].label} ${formatMiles(summary.distance_m[c])}`).join(', ')
  return (
    <div className="mt-2">
      <div
        className="flex h-2.5 overflow-hidden rounded-full bg-slate-100"
        role="img"
        aria-label={`${routeName} weather exposure: ${text}`}
      >
        {present.map((c) => (
          <span key={c} style={{ width: `${(summary.distance_m[c] / totalM) * 100}%`, background: RISK_STYLE[c].color }} />
        ))}
      </div>
      <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px]" aria-hidden>
        {present.map((c) => (
          <li key={c} className="flex items-center gap-1" style={{ color: RISK_STYLE[c].ink }}>
            <span className="size-2 rounded-sm" style={{ background: RISK_STYLE[c].color }} />
            {RISK_STYLE[c].label} <span className="tabular-nums">{formatMiles(summary.distance_m[c])}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function exposureNote(route: PlannedRoute): string | null {
  const d = route.risk_summary?.distance_m
  if (!d) return null
  const parts = (['no_travel', 'severe', 'high', 'unknown'] as const)
    .filter((c) => d[c] > 0)
    .map((c) => `${formatMiles(d[c])} ${RISK_STYLE[c].label}`)
  return parts.length ? parts.join(', ') : null
}

function RecommendationSummary({ plan }: { plan: PlanResponse }) {
  const rec = plan.recommendation
  if (!rec) return null
  if (rec.status === 'none_eligible') {
    return (
      <div role="status" className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2.5">
        <p className="text-sm font-semibold text-rose-900">No recommended route</p>
        <p className="mt-0.5 text-xs text-rose-900">{rec.explanation}</p>
        <ul className="mt-1.5 space-y-0.5 text-xs text-rose-800">
          {plan.routes.map((r) => (
            <li key={r.route_id}>
              <span className="font-medium">{r.name}:</span>{' '}
              {r.eligibility?.reasons.map((x) => x.message).join('; ') || 'eligible'}
            </li>
          ))}
        </ul>
        <p className="mt-1.5 text-[11px] text-rose-800">
          All routes stay visible for review. The least risky of them is not acceptable by these rules.
        </p>
      </div>
    )
  }
  const route = plan.routes.find((r) => r.route_id === rec.route_id)
  if (!route) return null
  const fastest = plan.routes.reduce((a, b) => (b.duration_s < a.duration_s ? b : a))
  const worst = route.risk_summary?.worst_known_risk ?? null
  const fastestNote = fastest.route_id !== route.route_id ? exposureNote(fastest) : null
  return (
    <div role="status" className="rounded-md border border-teal-600/30 bg-teal-50/50 px-3 py-2.5">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-teal-700">Recommended route</p>
      <p className="mt-0.5 text-sm font-semibold text-navy-900">
        {route.name} · {formatMiles(route.distance_m)} · {formatDuration(route.duration_s)}
      </p>
      <p className="mt-1 text-xs text-ink">{rec.explanation}</p>
      {fastest.route_id !== route.route_id && (
        <p className="mt-1 text-xs text-muted">
          {fastest.name} is {formatDuration(route.duration_s - fastest.duration_s)} faster
          {fastestNote ? ` but has ${fastestNote} exposure` : ''}
          {fastest.eligibility && !fastest.eligibility.eligible ? ' and is not eligible' : ''}.
        </p>
      )}
      {worst && worst !== 'low' && (
        <p className="mt-1.5 text-xs leading-5 text-ink">
          Residual risk on this route: <RiskBadge level={worst} />. Recommended does not mean risk-free.
        </p>
      )}
    </div>
  )
}

function RouteCard({
  plan,
  route,
  index,
  fastestId,
  selected,
  onSelect,
}: {
  plan: PlanResponse
  route: PlannedRoute
  index: number
  fastestId: string
  selected: boolean
  onSelect: () => void
}) {
  const summary = route.risk_summary
  const elig = route.eligibility
  const arrivalZone = plan.destination_timezone ?? plan.departure_timezone
  return (
    <li>
      <article
        aria-label={route.name}
        className={`rounded-lg border bg-white transition-shadow ${
          selected ? 'border-navy-700 shadow-md ring-1 ring-navy-700' : 'border-line hover:border-slate-300'
        }`}
      >
        <button
          type="button"
          aria-pressed={selected}
          onClick={onSelect}
          className="block w-full rounded-t-lg px-3 pt-2.5 pb-2 text-left"
        >
          <div className="flex items-start justify-between gap-2">
            <span className="flex items-center gap-2 text-sm font-semibold text-navy-900">
              <span className="h-1.5 w-5 rounded-full" style={{ background: routeColor(index) }} aria-hidden />
              <span className="whitespace-nowrap">{route.name}</span>
              {selected && <span className="chip bg-navy-900/5 font-normal text-navy-800">Viewing on map</span>}
            </span>
            <span className="flex flex-wrap justify-end gap-1">
              {route.is_recommended && <span className="chip bg-teal-600 text-white">Recommended</span>}
              {route.route_id === fastestId && plan.routes.length > 1 && (
                <span className="chip bg-slate-100 text-ink">Fastest</span>
              )}
              {elig?.eligible && !route.is_recommended && (
                <span className="chip bg-slate-100 text-ink">Eligible · rank {elig.rank}</span>
              )}
              {elig && !elig.eligible && <span className="chip bg-rose-50 text-rose-800">Not eligible</span>}
            </span>
          </div>
          <dl className="mt-2 grid grid-cols-3 gap-x-2 text-xs">
            <div>
              <dt className="text-[10px] font-medium uppercase tracking-wide text-muted">Distance</dt>
              <dd className="tabular-nums text-ink">{formatMiles(route.distance_m)}</dd>
            </div>
            <div>
              <dt className="text-[10px] font-medium uppercase tracking-wide text-muted">Drive time</dt>
              <dd className="tabular-nums text-ink">{formatDuration(route.duration_s)}</dd>
            </div>
            <div>
              <dt className="text-[10px] font-medium uppercase tracking-wide text-muted">Arrives</dt>
              <dd className="tabular-nums text-ink">{formatInZone(route.arrival_at, arrivalZone)}</dd>
            </div>
          </dl>
          {summary ? (
            <>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
                <RiskBadge level={summary.worst_known_risk} prefix="Worst " />
                <span>
                  Avg risk{' '}
                  {summary.average_risk == null ? (
                    <span>n/a (incomplete weather)</span>
                  ) : (
                    <span className="font-medium tabular-nums text-ink">{summary.average_risk.toFixed(2)}/4</span>
                  )}
                </span>
                <span>
                  Coverage <span className="tabular-nums text-ink">{Math.floor(summary.weather_coverage * 1000) / 10}%</span>
                </span>
              </div>
              <ExposureBar summary={summary} totalM={route.distance_m} routeName={route.name} />
            </>
          ) : (
            <p className="mt-2 text-xs text-muted">Weather not analysed</p>
          )}
        </button>
        {(elig && !elig.eligible) || route.warnings.length > 0 ? (
          <div className="space-y-1 px-3 pb-2">
            {elig && !elig.eligible && (
              <ul className="list-inside list-disc text-xs text-rose-800" aria-label={`${route.name} exclusion reasons`}>
                {elig.reasons.map((r) => (
                  <li key={r.code}>{r.message}</li>
                ))}
              </ul>
            )}
            {route.warnings.map((w) => (
              <p key={w} className="text-xs text-amber-800">
                {w}
              </p>
            ))}
          </div>
        ) : null}
        <details className="border-t border-line px-3 py-1.5 text-xs text-muted">
          <summary className="cursor-pointer py-0.5 font-medium text-ink">Details</summary>
          <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 pb-1">
            <dt>Truck routing</dt>
            <dd className="text-ink">{COMPAT_LABEL[route.truck_compatibility]}</dd>
            <dt>Timing</dt>
            <dd className="text-ink">
              {route.timing_source === 'provider_progress' ? 'Provider traffic-aware ETAs' : 'Approximate (average speed)'}
            </dd>
            {route.traffic_delay_s ? (
              <>
                <dt>Traffic delay</dt>
                <dd className="text-ink">{formatDuration(route.traffic_delay_s)}</dd>
              </>
            ) : null}
            <dt>Checkpoints</dt>
            <dd className="text-ink">
              {route.checkpoint_count}
              {summary &&
                ` (${RISK_ORDER.filter((c) => summary.checkpoint_counts[c] > 0)
                  .map((c) => `${summary.checkpoint_counts[c]} ${RISK_STYLE[c].label}`)
                  .join(', ')})`}
            </dd>
            {summary && Object.values(summary.high_or_worse_hazard_checkpoints).some((n) => n > 0) && (
              <>
                <dt>High+ hazards</dt>
                <dd className="text-ink">
                  {Object.entries(summary.high_or_worse_hazard_checkpoints)
                    .filter(([, n]) => n > 0)
                    .map(([h, n]) => `${h} at ${n} checkpoint${n > 1 ? 's' : ''}`)
                    .join(', ')}
                </dd>
              </>
            )}
          </dl>
        </details>
      </article>
    </li>
  )
}

export function RouteComparisonPanel(props: RouteComparisonPanelProps) {
  const { plan, isPlanning, error, onRetry, selectedRouteId, onSelectRoute } = props
  const copy = error != null ? errorCopy(error) : null

  return (
    <Panel id="route-comparison" title="Route comparison" subtitle="Ranked by weather risk at each checkpoint's ETA">
      <div aria-live="polite" aria-busy={isPlanning}>
        {isPlanning && (
          <div role="status" className="space-y-2">
            <p className="flex items-center gap-2 text-sm text-ink">
              <span className="size-3.5 animate-spin rounded-full border-2 border-teal-600 border-t-transparent" aria-hidden />
              Analyzing truck routes and weather forecasts…
            </p>
            <p className="text-xs text-muted">This usually takes a few seconds.</p>
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-24 animate-pulse rounded-lg bg-slate-100" aria-hidden />
            ))}
          </div>
        )}

        {!isPlanning && copy && (
          <div role="alert" className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2.5">
            <p className="text-sm font-semibold text-rose-900">{copy.title}</p>
            <p className="mt-0.5 text-xs text-rose-800">{copy.body}</p>
            {copy.retry && (
              <button
                type="button"
                onClick={onRetry}
                className="mt-2 min-h-8 rounded-md border border-rose-300 bg-white px-3 text-xs font-medium text-rose-900 hover:bg-rose-100"
              >
                Try again
              </button>
            )}
          </div>
        )}

        {!isPlanning && !copy && !plan && (
          <div className="rounded-md border border-dashed border-slate-300 bg-slate-50 px-3 py-3 text-xs text-muted">
            <p className="font-medium text-ink">No trip analysed yet</p>
            <ol className="mt-1 list-decimal space-y-0.5 pl-4">
              <li>Select an origin and destination from the search results.</li>
              <li>Check the departure time and its time zone.</li>
              <li>Analyze routes to compare up to three truck routes.</li>
            </ol>
            <p className="mt-2">Or open the demo scenario from the header to see every risk level.</p>
          </div>
        )}
      </div>

      {!isPlanning && !copy && plan && (
        <div className="space-y-3">
          <RecommendationSummary plan={plan} />
          <div className="space-y-0.5 text-xs">
            <p className="text-muted">
              {plan.route_count} of {plan.requested_route_count} routes · departs{' '}
              {formatInZone(plan.departure_at, plan.departure_timezone)} · {plan.load_weight_lb.toLocaleString()} lb cargo
            </p>
            <p className={TONE[WEATHER_STATUS[plan.weather_status].tone]}>{WEATHER_STATUS[plan.weather_status].text}</p>
          </div>
          {plan.warnings.map((w) => (
            <p key={w} role="status" className="rounded-md bg-amber-50 px-2.5 py-1.5 text-xs text-amber-900">
              {w}
            </p>
          ))}
          <ul className="space-y-2" aria-label="Routes">
            {plan.routes.map((route, index) => (
              <RouteCard
                key={route.route_id}
                plan={plan}
                route={route}
                index={index}
                fastestId={plan.routes.reduce((a, b) => (b.duration_s < a.duration_s ? b : a)).route_id}
                selected={route.route_id === selectedRouteId}
                onSelect={() => onSelectRoute(route.route_id)}
              />
            ))}
          </ul>
          {plan.weather && (
            <p className="text-[11px] text-muted">
              {plan.weather.provider_url ? (
                <a href={plan.weather.provider_url} target="_blank" rel="noreferrer" className="underline hover:text-ink">
                  {plan.weather.provider}
                </a>
              ) : (
                plan.weather.provider
              )}
              {plan.weather.retrieved_at &&
                ` · forecast retrieved ${formatInZone(plan.weather.retrieved_at, plan.departure_timezone)}`}
            </p>
          )}
          <p className="text-[11px] leading-relaxed text-muted">{plan.disclaimer}</p>
        </div>
      )}
    </Panel>
  )
}
