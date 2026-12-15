import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { api } from '../services/apiClient'
import { useDebouncedValue } from './useDebouncedValue'

export const GEOCODE_MIN_CHARS = 3
const DEBOUNCE_MS = 350

/**
 * Debounced location search. Results are keyed by query, and TanStack Query aborts
 * the in-flight request when the key changes, so stale responses are never shown.
 */
export function useGeocode(text: string, enabled: boolean) {
  const query = useDebouncedValue(text.trim(), DEBOUNCE_MS)
  const active = enabled && query.length >= GEOCODE_MIN_CHARS
  const result = useQuery({
    queryKey: ['geocode', query],
    queryFn: ({ signal }) => api.geocode(query, signal),
    enabled: active,
    staleTime: 5 * 60_000,
    retry: false,
    placeholderData: keepPreviousData,
  })
  const settling = enabled && text.trim() !== query
  return { ...result, query, active, settling }
}
