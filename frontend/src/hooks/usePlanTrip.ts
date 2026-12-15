import { useMutation } from '@tanstack/react-query'

import { api } from '../services/apiClient'
import type { PlanRequest } from '../types/api'

export function usePlanTrip() {
  return useMutation({ mutationFn: (body: PlanRequest) => api.planTrip(body) })
}
