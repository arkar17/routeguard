import { lazy, Suspense, useEffect, useState } from 'react'

import { type AppMode, AppHeader } from './components/AppHeader'
import { DemoBanner } from './components/DemoBanner'
import { ForecastTimeline } from './components/ForecastTimeline'
import { RouteComparisonPanel } from './components/RouteComparisonPanel'
import { TripPlannerPanel } from './components/TripPlannerPanel'
import { useDemoScenario } from './hooks/useDemoScenario'
import { usePlanTrip } from './hooks/usePlanTrip'
import type { PlanRequest, PlanResponse } from './types/api'

// MapLibre is ~1 MB minified; loading it lazily keeps it out of the initial shell bundle.
const MapWorkspace = lazy(() =>
  import('./components/MapWorkspace').then((m) => ({ default: m.MapWorkspace })),
)

function defaultSelection(plan: PlanResponse | null | undefined): string | null {
  return plan ? (plan.recommended_route_id ?? plan.routes[0]?.route_id ?? null) : null
}

export default function App() {
  const [mode, setMode] = useState<AppMode>('live')
  const [scenario, setScenario] = useState('mixed-risk')
  const planning = usePlanTrip()
  const demo = useDemoScenario(scenario, mode === 'demo')
  const [lastRequest, setLastRequest] = useState<PlanRequest | null>(null)
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null)
  const [showCheckpoints, setShowCheckpoints] = useState(true)

  // Live and demo results are kept apart; demo data is never used as a live fallback.
  const plan: PlanResponse | null = (mode === 'demo' ? demo.data : planning.data) ?? null
  const isLoading = mode === 'demo' ? demo.isFetching : planning.isPending
  const error = mode === 'demo' ? demo.error : planning.error

  // Selection follows the displayed plan: the recommended route first, otherwise Route A.
  // Selecting another route never changes the backend recommendation.
  const [selectionFor, setSelectionFor] = useState<PlanResponse | null>(null)
  if (plan !== selectionFor) {
    setSelectionFor(plan)
    setSelectedRouteId(defaultSelection(plan))
  }

  const submit = (request: PlanRequest) => {
    setLastRequest(request)
    planning.mutate(request)
  }

  // On stacked (narrow) layouts, bring the results into view once they arrive.
  useEffect(() => {
    if (plan && window.matchMedia('(max-width: 1279px)').matches) {
      document.getElementById('route-comparison')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }, [plan])

  const comparison = (
    <RouteComparisonPanel
      plan={plan}
      isPlanning={isLoading}
      error={error}
      onRetry={() => {
        if (mode === 'demo') void demo.refetch()
        else if (lastRequest) submit(lastRequest)
      }}
      selectedRouteId={selectedRouteId}
      onSelectRoute={setSelectedRouteId}
    />
  )

  return (
    <div className="flex min-h-full flex-col xl:h-full">
      <AppHeader mode={mode} onModeChange={setMode} />
      {mode === 'demo' && (
        <DemoBanner
          scenario={scenario}
          info={demo.data?.demo}
          onScenarioChange={setScenario}
          onExit={() => setMode('live')}
        />
      )}
      {/*
        Layout: stacked page on phones; planner beside the map on tablets/small laptops
        with results below; three columns (planner | map | routes) from 1280 px, where
        each side column scrolls on its own and the map fills the rest.
      */}
      <div className="grid flex-1 gap-3 p-3 md:grid-cols-[300px_minmax(0,1fr)] xl:min-h-0 xl:grid-cols-[300px_minmax(0,1fr)_360px] xl:overflow-hidden">
        <aside aria-label="Trip planning" className="min-w-0 xl:overflow-y-auto">
          <TripPlannerPanel
            onSubmit={submit}
            isPlanning={planning.isPending}
            disabled={mode === 'demo'}
          />
        </aside>
        <main className="flex min-w-0 flex-col gap-3 xl:min-h-0">
          <div className="h-[62vh] min-h-[340px] md:h-[70vh] xl:h-auto xl:min-h-0 xl:flex-1">
            <Suspense
              fallback={
                <div className="grid h-full place-items-center rounded-lg border border-line bg-slate-200 text-sm text-muted">
                  Loading map…
                </div>
              }
            >
              <MapWorkspace
                plan={plan}
                selectedRouteId={selectedRouteId}
                showCheckpoints={showCheckpoints}
                onSelectRoute={setSelectedRouteId}
                onToggleCheckpoints={setShowCheckpoints}
              />
            </Suspense>
          </div>
          <div className="hidden xl:block">
            <ForecastTimeline />
          </div>
        </main>
        <aside
          aria-label="Route results"
          className="min-w-0 md:col-span-2 xl:col-span-1 xl:overflow-y-auto"
        >
          {comparison}
          <div className="mt-3 xl:hidden">
            <ForecastTimeline />
          </div>
        </aside>
      </div>
    </div>
  )
}
