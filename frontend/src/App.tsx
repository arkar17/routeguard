import { AppHeader } from './components/AppHeader'
import { ForecastTimeline } from './components/ForecastTimeline'
import { MapWorkspace } from './components/MapWorkspace'
import { RouteComparisonPanel } from './components/RouteComparisonPanel'
import { TripPlannerPanel } from './components/TripPlannerPanel'

export default function App() {
  return (
    <div className="flex h-full flex-col">
      <AppHeader />
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4 lg:flex-row lg:overflow-hidden">
        <aside className="w-full shrink-0 space-y-4 lg:w-80 lg:overflow-y-auto" aria-label="Trip planning">
          <TripPlannerPanel />
        </aside>
        <main className="flex min-h-0 flex-1 flex-col gap-4">
          <div className="h-[55vh] lg:h-auto lg:min-h-0 lg:flex-1">
            <MapWorkspace />
          </div>
          <div className="grid shrink-0 gap-4 xl:grid-cols-2">
            <RouteComparisonPanel />
            <ForecastTimeline />
          </div>
        </main>
      </div>
    </div>
  )
}
