import { DEMO_SCENARIOS } from '../hooks/useDemoScenario'
import type { DemoInfo } from '../types/api'

interface DemoBannerProps {
  scenario: string
  info: DemoInfo | undefined
  onScenarioChange: (name: string) => void
  onExit: () => void
}

/** Persistent label for synthetic results. Shown for the whole time demo mode is active. */
export function DemoBanner({ scenario, info, onScenarioChange, onExit }: DemoBannerProps) {
  return (
    <div
      role="region"
      aria-label="Demonstration mode"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 sm:px-5"
    >
      <p className="font-semibold uppercase tracking-wide">Simulated Data — Demonstration Only</p>
      <p className="min-w-0 flex-1 basis-64 text-amber-900">
        {info?.description ??
          'Synthetic routes and weather, analysed by the real risk and recommendation engine. Not a forecast and not navigation guidance.'}
      </p>
      <div className="flex items-center gap-2">
        <label htmlFor="demo-scenario" className="sr-only">
          Demonstration scenario
        </label>
        <select
          id="demo-scenario"
          value={scenario}
          onChange={(e) => onScenarioChange(e.target.value)}
          className="min-h-8 rounded border border-amber-400 bg-white px-2 text-xs"
        >
          {DEMO_SCENARIOS.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={onExit}
          className="min-h-8 rounded border border-amber-500 bg-white px-2.5 font-medium hover:bg-amber-100"
        >
          Return to live planning
        </button>
      </div>
    </div>
  )
}
