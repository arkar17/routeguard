import { Panel, PlaceholderNote } from './Panel'

const fieldClass =
  'mt-1 w-full rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-sm text-slate-500 disabled:cursor-not-allowed'

/** Layout placeholder for the trip form. Inputs are disabled until G2 wires up planning. */
export function TripPlannerPanel() {
  return (
    <Panel title="Plan a trip" subtitle="Origin, destination, departure and load">
      <form className="space-y-3" aria-describedby="planner-status" onSubmit={(e) => e.preventDefault()}>
        <fieldset disabled className="space-y-3">
          <label className="block text-xs font-medium text-slate-700">
            Origin
            <input className={fieldClass} placeholder="e.g. Chicago, IL" />
          </label>
          <label className="block text-xs font-medium text-slate-700">
            Destination
            <input className={fieldClass} placeholder="e.g. Nashville, TN" />
          </label>
          <label className="block text-xs font-medium text-slate-700">
            Departure (local time)
            <input type="datetime-local" className={fieldClass} />
          </label>
          <label className="block text-xs font-medium text-slate-700">
            Cargo weight (lb)
            <input type="number" inputMode="numeric" className={fieldClass} placeholder="e.g. 42000" />
          </label>
          <div>
            <span className="block text-xs font-medium text-slate-700">Checkpoint interval</span>
            <div className="mt-1 grid grid-cols-3 gap-1" role="group" aria-label="Checkpoint interval">
              {[10, 25, 50].map((miles) => (
                <button
                  key={miles}
                  type="button"
                  className="rounded-md border border-slate-300 bg-slate-50 py-1.5 text-xs text-slate-500 disabled:cursor-not-allowed"
                >
                  {miles} mi
                </button>
              ))}
            </div>
          </div>
          <button
            type="submit"
            className="w-full rounded-md bg-teal-600 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            Compare routes
          </button>
        </fieldset>
      </form>
      <div id="planner-status" className="mt-3">
        <PlaceholderNote>Trip planning is not connected yet. It arrives in the next build stage.</PlaceholderNote>
      </div>
    </Panel>
  )
}
