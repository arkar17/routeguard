import type { ApiErrorBody, HealthResponse } from '../types/api'

const API_BASE = '/api'
const DEFAULT_TIMEOUT_MS = 10_000

/** A failed API call. `status` is 0 when the backend could not be reached. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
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

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS)
  const signal = init.signal ? AbortSignal.any([init.signal, controller.signal]) : controller.signal

  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal,
      headers: { Accept: 'application/json', ...init.headers },
    })
  } catch {
    throw new ApiError(0, 'backend_unreachable', 'The RouteGuard API could not be reached.')
  } finally {
    window.clearTimeout(timer)
  }

  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    if (isApiErrorBody(body)) throw new ApiError(response.status, body.code, body.message)
    // The Vite dev proxy answers 502/504 when Django is not running.
    throw new ApiError(response.status, 'http_error', `Request failed with HTTP ${response.status}.`)
  }
  return body as T
}

export const api = {
  health: (signal?: AbortSignal) => request<HealthResponse>('/health', { signal }),
}
