import { useQuery } from '@tanstack/react-query'

import { api } from '../services/apiClient'
import type { CorridorRequest, PlanResponse } from '../types/api'

/** The backend accepts at most 5,000 points per route; the corridor needs far fewer. */
const MAX_POINTS_PER_ROUTE = 2_000

/** Evenly thins a line to at most `max` points, always keeping both ends. Corridor cells
 * are >= 25 km wide and the backend thins to a quarter cell anyway, so nothing visible is lost. */
export function thinLine(coords: [number, number][], max = MAX_POINTS_PER_ROUTE): [number, number][] {
  if (coords.length <= max) return coords
  const stride = Math.ceil((coords.length - 1) / (max - 1))
  const out: [number, number][] = []
  for (let i = 0; i < coords.length - 1; i += stride) out.push(coords[i]!)
  out.push(coords[coords.length - 1]!)
  return out
}

export function corridorRequest(plan: PlanResponse): CorridorRequest {
  return {
    routes: plan.routes.map((r) => ({ coordinates: thinLine(r.geometry.coordinates) })),
    load_weight_lb: plan.load_weight_lb,
  }
}

/**
 * Corridor forecast for the displayed plan, loaded after (and independently of) the route
 * analysis. Keyed by mode + trip id / scenario, so data can never attach to another trip,
 * and a superseded request is aborted. The slider, layer, opacity and route selection are
 * local UI state and never refetch.
 */
export function useCorridorForecast(plan: PlanResponse | null, scenario: string) {
  const isDemo = plan?.mode === 'demo'
  return useQuery({
    queryKey: isDemo ? ['corridor', 'demo', scenario] : ['corridor', 'live', plan?.trip_id ?? null],
    queryFn: ({ signal }) =>
      isDemo ? api.demoCorridor(scenario, signal) : api.corridor(corridorRequest(plan!), signal),
    enabled: Boolean(plan && plan.routes.length > 0),
    staleTime: Infinity,
    gcTime: 5 * 60_000,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
}
