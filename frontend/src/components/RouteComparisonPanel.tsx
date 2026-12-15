import { ApiError } from '../services/apiClient'
import type { PlannedRoute, PlanResponse } from '../types/api'
import { formatDuration, formatInZone, formatMiles } from '../utils/format'
import { routeColor } from '../utils/routeStyle'
import { Panel, PlaceholderNote } from './Panel'

interface RouteComparisonPanelProps {
  plan: PlanResponse | null
  isPlanning: boolean
  error: unknown
  onRetry: () => void
  selectedRouteId: string | null
  onSelectRoute: (routeId: string) => void
  showCheckpoints: boolean
  onToggleCheckpoints: (show: boolean) => void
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
        body: 'The server credentials or the provider allowance (quota) may be exhausted. Try again later.',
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

const COMPAT_LABEL: Record<PlannedRoute['truck_compatibility'], { text: string; cls: string }> = {
  compatible: { text: 'Truck route', cls: 'bg-teal-50 text-teal-700' },
  incompatible_sections: { text: 'Not fully truck-compatible', cls: 'bg-rose-50 text-rose-700' },
  unknown: { text: 'Truck compatibility unknown', cls: 'bg-amber-50 text-amber-700' },
}

export function RouteComparisonPanel(props: RouteComparisonPanelProps) {
  const { plan, isPlanning, error, onRetry, selectedRouteId, onSelectRoute } = props

  return (
    <Panel
      title="Route comparison"
      subtitle="Up to three truck routes. Weather risk at each checkpoint ETA arrives next"
    >
      {isPlanning && (
        <p role="status" className="flex items-center gap-2 text-sm text-slate-600">
          <span className="size-3 animate-spin rounded-full border-2 border-teal-600 border-t-transparent" />
          Requesting truck routes from TomTom…
        </p>
      )}

      {!isPlanning && error != null && (
        <div role="alert" className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2">
          <p className="text-sm font-medium text-rose-800">{errorCopy(error).title}</p>
          <p className="mt-0.5 text-xs text-rose-700">{errorCopy(error).body}</p>
          {errorCopy(error).retry && (
            <button
              type="button"
              onClick={onRetry}
              className="mt-2 rounded border border-rose-300 px-2 py-0.5 text-xs text-rose-800 hover:bg-rose-100"
            >
              Retry
            </button>
          )}
        </div>
      )}

      {!isPlanning && error == null && !plan && (
        <PlaceholderNote>No trip planned yet. Choose an origin and destination to compare routes.</PlaceholderNote>
      )}

      {!isPlanning && error == null && plan && (
        <div className="space-y-2">
          {plan.warnings.map((w) => (
            <p key={w} role="status" className="rounded bg-amber-50 px-2 py-1 text-xs text-amber-800">
              {w}
            </p>
          ))}
          <div className="flex items-center justify-between text-[11px] text-slate-500">
            <span>
              {plan.route_count} of {plan.requested_route_count} routes · departs{' '}
              {formatInZone(plan.departure_at, plan.departure_timezone)}
            </span>
            <label className="flex items-center gap-1">
              <input
                type="checkbox"
                checked={props.showCheckpoints}
                onChange={(e) => props.onToggleCheckpoints(e.target.checked)}
                className="accent-teal-600"
              />
              Checkpoints
            </label>
          </div>
          <ul className="space-y-2" aria-label="Routes">
            {plan.routes.map((route, index) => {
              const selected = route.route_id === selectedRouteId
              const compat = COMPAT_LABEL[route.truck_compatibility]
              const arrivalZone = plan.destination_timezone ?? plan.departure_timezone
              return (
                <li key={route.route_id}>
                  <button
                    type="button"
                    aria-pressed={selected}
                    onClick={() => onSelectRoute(route.route_id)}
                    className={`w-full rounded-md border px-3 py-2 text-left transition ${
                      selected ? 'border-navy-700 bg-slate-50 ring-1 ring-navy-700' : 'border-slate-200 hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-2 text-sm font-semibold text-navy-900">
                        <span className="h-1.5 w-5 rounded-full" style={{ background: routeColor(index) }} aria-hidden />
                        {route.name}
                      </span>
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${compat.cls}`}>{compat.text}</span>
                    </div>
                    <dl className="mt-1 grid grid-cols-3 gap-x-2 text-xs text-slate-600">
                      <div>
                        <dt className="text-[10px] uppercase tracking-wide text-slate-400">Distance</dt>
                        <dd>{formatMiles(route.distance_m)}</dd>
                      </div>
                      <div>
                        <dt className="text-[10px] uppercase tracking-wide text-slate-400">Drive time</dt>
                        <dd>{formatDuration(route.duration_s)}</dd>
                      </div>
                      <div>
                        <dt className="text-[10px] uppercase tracking-wide text-slate-400">Checkpoints</dt>
                        <dd>{route.checkpoint_count}</dd>
                      </div>
                    </dl>
                    <p className="mt-1 text-[11px] text-slate-500">
                      Arrives {formatInZone(route.arrival_at, arrivalZone)}
                      {route.traffic_delay_s ? ` · traffic +${formatDuration(route.traffic_delay_s)}` : ''}
                    </p>
                    <p className="mt-1 text-[11px] italic text-slate-400">Weather analysis pending</p>
                    {route.warnings.map((w) => (
                      <p key={w} className="mt-1 text-[11px] text-rose-700">
                        {w}
                      </p>
                    ))}
                  </button>
                </li>
              )
            })}
          </ul>
          <p className="text-[10px] text-slate-400">{plan.disclaimer}</p>
        </div>
      )}
    </Panel>
  )
}
