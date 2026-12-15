/** Response of GET /api/health. Mirrors routing/api/views.py::HealthView. */
export interface HealthResponse {
  status: 'ok'
  service: string
}

/** Error envelope planned for all API errors (docs/architecture.md §4.4). */
export interface ApiErrorBody {
  code: string
  message: string
  details?: Record<string, unknown>
}
