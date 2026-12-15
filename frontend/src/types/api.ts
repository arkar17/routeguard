/** Response of GET /api/health. Mirrors routing/api/views.py::HealthView. */
export interface HealthResponse {
  status: 'ok'
  service: string
}

/** Error envelope used by every API error (docs/architecture.md §4.4). */
export interface ApiErrorBody {
  code: string
  message: string
  details?: Record<string, unknown>
}

export interface GeocodeResult {
  id: string | null
  label: string
  latitude: number
  longitude: number
  country_code: string | null
  country: string | null
  region: string | null
  municipality: string | null
  result_type: string
  confidence: number | null
  /** IANA zone resolved from coordinates; null when not reliably resolved. */
  timezone: string | null
}

export interface GeocodeResponse {
  query: string
  results: GeocodeResult[]
}

export interface PlanLocation {
  label: string
  latitude: number
  longitude: number
}

export type CheckpointInterval = 10 | 25 | 50

export interface PlanRequest {
  origin: PlanLocation
  destination: PlanLocation
  /** Origin-local wall time, e.g. 2026-12-16T08:00:00 (no offset). */
  departure_local: string
  departure_timezone: string
  load_weight_lb: number
  checkpoint_interval_miles: CheckpointInterval
}

export interface Checkpoint {
  checkpoint_id: string
  sequence: number
  latitude: number
  longitude: number
  distance_m: number
  distance_miles: number
  travel_time_s: number
  eta: string
  is_origin: boolean
  is_destination: boolean
  attributed_distance_m: number
}

export type TruckCompatibility = 'compatible' | 'incompatible_sections' | 'unknown'

export interface PlannedRoute {
  route_id: string
  provider_index: number
  name: string
  distance_m: number
  duration_s: number
  no_traffic_duration_s: number | null
  traffic_delay_s: number | null
  departure_at: string
  arrival_at: string
  geometry: { type: 'LineString'; coordinates: [number, number][] }
  timing_source: 'provider_progress' | 'approximate_average_speed'
  timing_breakpoint_count: number
  truck_compatibility: TruckCompatibility
  unsupported_sections: { travel_mode: string; start_distance_m: number; end_distance_m: number }[]
  warnings: string[]
  eligibility_inputs: {
    truck_compatible: boolean
    within_reference_weight: boolean
    provider_timing: boolean
  }
  checkpoint_count: number
  checkpoints: Checkpoint[]
}

export interface PlanResponse {
  trip_id: string
  origin: PlanLocation
  destination: PlanLocation
  departure_at: string
  departure_timezone: string
  destination_timezone: string | null
  load_weight_lb: number
  checkpoint_interval_miles: CheckpointInterval
  vehicle: {
    assumed_empty_weight_lb: number
    reference_gross_limit_lb: number
    axles: number
    trailers_assumed: number
    combined_weight_lb: number
    routing_weight_kg: number
    exceeds_reference_gross_limit: boolean
  }
  route_count: number
  requested_route_count: number
  routes: PlannedRoute[]
  warnings: string[]
  weather_status: 'not_implemented'
  disclaimer: string
}
