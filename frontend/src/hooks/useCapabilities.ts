import { useQuery } from '@tanstack/react-query'

import { api } from '../services/apiClient'

/** What this deployment allows (e.g. live planning switched off on the hosted demo). */
export function useCapabilities() {
  return useQuery({
    queryKey: ['capabilities'],
    queryFn: ({ signal }) => api.capabilities(signal),
    staleTime: Infinity,
    retry: 1,
  })
}
