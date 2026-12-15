import type {
  ApiErrorBody,
  CapabilitiesResponse,
  CorridorRequest,
  CorridorResponse,
  GeocodeResponse,
  HealthResponse,
  PlanRequest,
  PlanResponse,
} from '../types/api'

const API_BASE = '/api'
const DEFAULT_TIMEOUT_MS = 10_000
// The backend allows TomTom 20 s plus one retry before answering.
const PLAN_TIMEOUT_MS = 50_000
// Up to 6 Open-Meteo batches, 2 at a time, 12 s each plus one retry.
const CORRIDOR_TIMEOUT_MS = 60_000

/** A failed API call. `status` is 0 when the backend could not be reached. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown> | undefined
  readonly retryAfterSeconds: number | null

  constructor(
    status: number,
    code: string,
    message: string,
    details?: Record<string, unknown>,
    retryAfterSeconds: number | null = null,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
    this.retryAfterSeconds = retryAfterSeconds
  }
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as ApiErrorBody).code === 'string' &&
    typeof (value as ApiErrorBody).message === 'string'
  )
}

interface RequestOptions extends RequestInit {
  timeoutMs?: number
}

async function request<T>(path: string, init: RequestOptions = {}): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, ...fetchInit } = init
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), timeoutMs)
  const signal = fetchInit.signal
    ? AbortSignal.any([fetchInit.signal, controller.signal])
    : controller.signal

  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...fetchInit,
      signal,
      headers: { Accept: 'application/json', ...fetchInit.headers },
    })
  } catch (error) {
    // Caller-initiated cancellation (stale query) is not an application error.
    if (fetchInit.signal?.aborted) throw error
    if (controller.signal.aborted) {
      throw new ApiError(0, 'client_timeout', 'The request took too long. Please try again.')
    }
    throw new ApiError(0, 'backend_unreachable', 'The RouteGuard API could not be reached.')
  } finally {
    window.clearTimeout(timer)
  }

  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const retryAfter = Number(response.headers.get('Retry-After'))
    const retryAfterSeconds = Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null
    if (isApiErrorBody(body)) {
      throw new ApiError(response.status, body.code, body.message, body.details, retryAfterSeconds)
    }
    // The Vite dev proxy answers 502/504 without a JSON body when Django is down.
    throw new ApiError(
      response.status,
      response.status >= 502 ? 'backend_unreachable' : 'http_error',
      `Request failed with HTTP ${response.status}.`,
    )
  }
  return body as T
}

export const api = {
  health: (signal?: AbortSignal) => request<HealthResponse>('/health', { signal }),
  capabilities: (signal?: AbortSignal) => request<CapabilitiesResponse>('/capabilities', { signal }),
  geocode: (query: string, signal?: AbortSignal) =>
    request<GeocodeResponse>(`/geocode?${new URLSearchParams({ q: query })}`, { signal }),
  demoScenario: (name: string, signal?: AbortSignal) =>
    request<PlanResponse>(`/demo/scenario?${new URLSearchParams({ name })}`, { signal }),
  demoCorridor: (name: string, signal?: AbortSignal) =>
    request<CorridorResponse>(`/demo/corridor?${new URLSearchParams({ name })}`, { signal }),
  corridor: (body: CorridorRequest, signal?: AbortSignal) =>
    request<CorridorResponse>('/weather/corridor', {
      method: 'POST',
      body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json' },
      signal,
      timeoutMs: CORRIDOR_TIMEOUT_MS,
    }),
  planTrip: (body: PlanRequest) =>
    request<PlanResponse>('/trips/plan', {
      method: 'POST',
      body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json' },
      timeoutMs: PLAN_TIMEOUT_MS,
    }),
}
