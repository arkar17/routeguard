import type { FeatureCollection, Polygon } from 'geojson'

/** Response of GET /api/health. Mirrors routing/api/views.py::HealthView. */
export interface HealthResponse {
  status: 'ok'
  service: string
}

/** Response of GET /api/capabilities: whether this deployment allows live planning. */
export interface CapabilitiesResponse {
  live_planning: boolean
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

export type RiskLevel = 'low' | 'moderate' | 'high' | 'severe' | 'no_travel'
export type RiskCategory = RiskLevel | 'unknown'
export type Hazard = 'wind' | 'rain' | 'snow'

export interface CheckpointWeather {
  wind_speed_mph: number | null
  wind_gust_mph: number | null
  rain_inches_per_hour: number | null
  snowfall_inches_per_hour: number | null
  complete: boolean
  missing: Hazard[]
  match: {
    wind_method: 'exact' | 'interpolated' | 'unavailable'
    wind_times: string[]
    /** (start, end] UTC accumulation interval used for rain and snow. */
    precipitation_interval: [string, string] | null
  }
}

export interface CheckpointRisk {
  wind_base: RiskLevel | null
  wind: RiskLevel | null
  rain: RiskLevel | null
  snow: RiskLevel | null
  combined: RiskCategory
  worst_known: RiskLevel | null
  dominant_hazards: Hazard[]
  cargo_escalated: boolean
  escalation_reason: string | null
}

export interface ExposureSegment {
  start_m: number
  end_m: number
  /** Route geometry slice [from, to) between the interpolated start and end points. */
  vertex_range: [number, number]
  start: [number, number]
  end: [number, number]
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
  segment: ExposureSegment | null
  weather: CheckpointWeather | null
  risk?: CheckpointRisk
}

export interface RouteRiskSummary {
  distance_m: Record<RiskCategory, number>
  distance_miles: Record<RiskCategory, number>
  incomplete_weather_m: number
  /** Share (0..1) of route distance with complete weather. */
  weather_coverage: number
  worst_known_risk: RiskLevel | null
  /** Distance-weighted mean of levels 0..4; null unless weather is complete. */
  average_risk: number | null
  checkpoint_counts: Record<RiskCategory, number>
  high_or_worse_hazard_checkpoints: Record<Hazard, number>
}

export type IneligibilityCode =
  | 'TRUCK_COMPATIBILITY_UNKNOWN'
  | 'UNSUPPORTED_TRAVEL_MODE'
  | 'REFERENCE_VEHICLE_OVERWEIGHT'
  | 'APPROXIMATE_ETA'
  | 'INCOMPLETE_WEATHER'
  | 'NO_TRAVEL_WEATHER'

export interface RouteEligibility {
  eligible: boolean
  reasons: { code: IneligibilityCode; message: string }[]
  /** 1-based rank among eligible routes. */
  rank: number | null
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
  risk_summary: RouteRiskSummary | null
  eligibility: RouteEligibility | null
  is_recommended: boolean
  checkpoint_count: number
  checkpoints: Checkpoint[]
}

export type WeatherStatus = 'complete' | 'partial' | 'unavailable' | 'not_requested'

export interface DemoInfo {
  scenario: string
  /** Always "Simulated Data — Demonstration Only". */
  label: string
  title: string
  description: string
  available_scenarios: string[]
}

export interface PlanResponse {
  /** "demo" responses come only from GET /api/demo/scenario and are synthetic. */
  mode: 'live' | 'demo'
  demo?: DemoInfo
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
  weather_status: WeatherStatus
  weather: {
    provider: string
    provider_url: string | null
    retrieved_at: string | null
    forecast_window: [string, string] | null
    unique_locations: number
    checkpoints_analysed: number
    http_requests: number
    units: { wind: 'mph'; rain: 'in/h'; snowfall: 'in/h' }
  } | null
  recommendation: {
    status: 'recommended' | 'none_eligible'
    route_id: string | null
    ranking: string[]
    explanation: string
    criteria: string[]
  } | null
  recommended_route_id: string | null
  timings_ms: Record<string, number>
  disclaimer: string
}

// --- G5: corridor weather (POST /api/weather/corridor, GET /api/demo/corridor) ------------

/** Risk index per cell and hour: 0 Low … 4 No Travel; null = Unknown (never Low). */
export type CorridorRiskIndex = 0 | 1 | 2 | 3 | 4 | null

export interface CorridorCell {
  id: string
  center: [number, number]
  /** 49 values aligned with `forecast_hours`; null = unavailable, never zero. */
  wind_mph: (number | null)[]
  rain_in_per_hour: (number | null)[]
  snow_in_per_hour: (number | null)[]
  risk: CorridorRiskIndex[]
}

export interface CorridorResponse {
  mode: 'live' | 'demo'
  /** Hour 0: the current UTC hour when the corridor was requested. Not a model run time. */
  forecast_reference_at: string
  /** When the provider data was fetched; null for simulated data. */
  retrieved_at: string | null
  forecast_hours: number[]
  frame_times: string[]
  weather_status: 'complete' | 'partial' | 'unavailable'
  sampling: {
    cell_count: number
    grid_resolution_km: number
    corridor_half_width_km: number
    method: string
  }
  request: { locations: number; variables: number; hours_requested: number; http_requests: number }
  /** Cell polygons once; feature `id` is the index into `cells`. */
  geometry: FeatureCollection<Polygon, { cell_id: string }>
  cells: CorridorCell[]
  warnings: string[]
  attribution: string
}

export interface CorridorRequest {
  routes: { coordinates: [number, number][] }[]
  load_weight_lb: number
}
