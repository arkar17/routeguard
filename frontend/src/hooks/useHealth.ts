import { useQuery } from '@tanstack/react-query'

import { api } from '../services/apiClient'

/** Polls the backend liveness endpoint. It costs no provider quota. */
export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: ({ signal }) => api.health(signal),
    refetchInterval: 30_000,
    retry: 1,
  })
}
