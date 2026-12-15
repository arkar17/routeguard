import { lazy, Suspense, useState } from 'react'

import { AppHeader } from './components/AppHeader'
import { ForecastTimeline } from './components/ForecastTimeline'
import { RouteComparisonPanel } from './components/RouteComparisonPanel'
import { TripPlannerPanel } from './components/TripPlannerPanel'
import { usePlanTrip } from './hooks/usePlanTrip'
import type { PlanRequest } from './types/api'

// MapLibre is ~1 MB minified; loading it lazily keeps it out of the initial shell bundle.
const MapWorkspace = lazy(() =>
  import('./components/MapWorkspace').then((m) => ({ default: m.MapWorkspace })),
)

export default function App() {
  const planning = usePlanTrip()
  const [lastRequest, setLastRequest] = useState<PlanRequest | null>(null)
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null)
  const [showCheckpoints, setShowCheckpoints] = useState(true)

  const submit = (request: PlanRequest) => {
    setLastRequest(request)
    planning.mutate(request, {
      onSuccess: (plan) => setSelectedRouteId(plan.recommended_route_id ?? plan.routes[0]?.route_id ?? null),
    })
  }
  const plan = planning.data ?? null

  return (
    <div className="flex h-full flex-col">
      <AppHeader />
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4 lg:flex-row lg:overflow-hidden">
        <aside className="w-full shrink-0 space-y-4 lg:w-80 lg:overflow-y-auto" aria-label="Trip planning">
          <TripPlannerPanel onSubmit={submit} isPlanning={planning.isPending} />
        </aside>
        <main className="flex min-h-0 flex-1 flex-col gap-4">
          <div className="h-[55vh] lg:h-auto lg:min-h-0 lg:flex-1">
            <Suspense
              fallback={
                <div className="grid h-full place-items-center rounded-lg border border-slate-200 bg-slate-200 text-sm text-slate-500">
                  Loading map…
                </div>
              }
            >
              <MapWorkspace
                plan={plan}
                selectedRouteId={selectedRouteId}
                showCheckpoints={showCheckpoints}
                onSelectRoute={setSelectedRouteId}
              />
            </Suspense>
          </div>
          <div className="grid shrink-0 gap-4 xl:grid-cols-2 xl:max-h-[40vh] xl:overflow-y-auto">
            <RouteComparisonPanel
              plan={plan}
              isPlanning={planning.isPending}
              error={planning.error}
              onRetry={() => lastRequest && submit(lastRequest)}
              selectedRouteId={selectedRouteId}
              onSelectRoute={setSelectedRouteId}
              showCheckpoints={showCheckpoints}
              onToggleCheckpoints={setShowCheckpoints}
            />
            <ForecastTimeline />
          </div>
        </main>
      </div>
    </div>
  )
}
