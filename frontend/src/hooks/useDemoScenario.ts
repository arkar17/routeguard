import { useQuery } from '@tanstack/react-query'

import { api } from '../services/apiClient'

export const DEMO_SCENARIOS = [
  { id: 'mixed-risk', name: 'Mixed risk' },
  { id: 'no-eligible-route', name: 'No eligible route' },
] as const

/** Loads a labelled synthetic scenario. Only runs when the user explicitly enters demo mode. */
export function useDemoScenario(name: string, enabled: boolean) {
  return useQuery({
    queryKey: ['demo-scenario', name],
    queryFn: ({ signal }) => api.demoScenario(name, signal),
    enabled,
    staleTime: Infinity,
    retry: false,
  })
}
