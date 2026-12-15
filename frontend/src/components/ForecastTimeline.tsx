import { FORECAST_FRAME_COUNT, formatForecastOffset } from '../utils/time'
import { Panel, PlaceholderNote } from './Panel'

/** Layout placeholder for the 0–48 h corridor-weather slider (implemented in G5). */
export function ForecastTimeline() {
  const maxOffset = FORECAST_FRAME_COUNT - 1
  return (
    <Panel
      title="Corridor weather timeline"
      subtitle="Weather for one forecast hour across the corridor. Separate from route risk"
    >
      <label htmlFor="forecast-hour" className="sr-only">
        Forecast hour after departure
      </label>
      <input
        id="forecast-hour"
        type="range"
        min={0}
        max={maxOffset}
        step={1}
        defaultValue={0}
        disabled
        className="w-full accent-teal-600 disabled:cursor-not-allowed disabled:opacity-50"
      />
      <div className="mt-1 flex justify-between text-[11px] text-slate-500" aria-hidden>
        <span>{formatForecastOffset(0)}</span>
        <span>{formatForecastOffset(24)}</span>
        <span>{formatForecastOffset(maxOffset)}</span>
      </div>
      <div className="mt-3">
        <PlaceholderNote>No forecast loaded. Plan a trip to explore 49 hourly frames.</PlaceholderNote>
      </div>
    </Panel>
  )
}
