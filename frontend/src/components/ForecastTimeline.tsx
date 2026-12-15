import { useEffect, useState } from 'react'

import { ApiError } from '../services/apiClient'
import type { CorridorResponse } from '../types/api'
import { CORRIDOR_LAYERS, type CorridorLayer, legendFor } from '../utils/corridorStyle'
import { formatFrameTime } from '../utils/format'

const LAST_HOUR = 48
const PLAY_STEP_MS = 800

interface ForecastTimelineProps {
  hasPlan: boolean
  corridor: CorridorResponse | undefined
  isLoading: boolean
  error: Error | null
  onRetry: () => void
  timeZone: string | null
  departureAt: string | null
  hour: number
  onHourChange: (hour: number) => void
  layer: CorridorLayer
  onLayerChange: (layer: CorridorLayer) => void
  visible: boolean
  onVisibleChange: (visible: boolean) => void
  opacity: number
  onOpacityChange: (opacity: number) => void
}

function prefersReducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/**
 * Corridor forecast controls: weather across the whole corridor at ONE forecast hour
 * (0–48 h from the reference hour). This never changes route risk, eligibility or the
 * recommendation, which always use the weather at each checkpoint's own ETA.
 */
export function ForecastTimeline(props: ForecastTimelineProps) {
  const { hasPlan, corridor, isLoading, error, onRetry, hour, onHourChange } = props
  const [playing, setPlaying] = useState(false)

  // Optional playback: one bounded timer, stops at hour 48, on unmount and on new data.
  useEffect(() => {
    if (!playing || hour >= LAST_HOUR) return
    const timer = window.setTimeout(() => {
      onHourChange(hour + 1)
      if (hour + 1 >= LAST_HOUR) setPlaying(false) // stops at +48 h, no loop
    }, PLAY_STEP_MS)
    return () => window.clearTimeout(timer)
  }, [playing, hour, onHourChange])
  const [playingFor, setPlayingFor] = useState(corridor)
  if (playingFor !== corridor) {
    setPlayingFor(corridor)
    setPlaying(false)
  }

  const shell = (body: React.ReactNode) => (
    <section
      aria-labelledby="forecast-title"
      className="shrink-0 rounded-lg border border-line bg-white px-3 py-2 text-xs text-ink shadow-xs"
    >
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <h2 id="forecast-title" className="text-sm font-semibold">
          Corridor forecast
        </h2>
        <span className="text-muted">
          Weather across the corridor at the selected hour. Route risk and the recommendation use each
          checkpoint&apos;s own ETA and never change here.
        </span>
      </div>
      {body}
    </section>
  )

  if (!hasPlan) {
    return shell(<p className="mt-1.5 text-muted">Analyze routes to load the 0–48 h corridor forecast.</p>)
  }
  if (isLoading && !corridor) {
    return shell(
      <p role="status" className="mt-1.5 flex items-center gap-2 text-muted">
        <span className="size-3 animate-spin rounded-full border-2 border-teal-600 border-t-transparent" aria-hidden />
        Loading corridor forecast… Route results above are already final.
      </p>,
    )
  }
  if (error || !corridor) {
    const rateLimited = error instanceof ApiError && error.status === 429
    return shell(
      <div role="alert" className="mt-1.5 flex flex-wrap items-center gap-2">
        <span className="text-rose-700">
          Corridor weather is unavailable{error ? `: ${error.message}` : '.'}
          {rateLimited ? '' : ' Route results and the recommendation are unaffected.'}
        </span>
        <button
          type="button"
          onClick={onRetry}
          className="min-h-8 rounded-md bg-white px-2.5 font-medium text-ink ring-1 ring-line hover:bg-slate-50"
        >
          Retry corridor forecast
        </button>
      </div>,
    )
  }

  const zone = props.timeZone ?? 'UTC'
  const frameIso = corridor.frame_times[hour] ?? corridor.forecast_reference_at
  const frameLabel = formatFrameTime(frameIso, zone)
  const reference = Date.parse(corridor.forecast_reference_at)
  const departureOffset = props.departureAt ? (Date.parse(props.departureAt) - reference) / 3_600_000 : null
  const departureHour =
    departureOffset !== null && departureOffset >= 0 && departureOffset <= LAST_HOUR ? Math.floor(departureOffset) : null
  const legend = legendFor(props.layer)
  const isDemo = corridor.mode === 'demo'
  const unavailable = corridor.weather_status === 'unavailable'
  const reducedMotion = prefersReducedMotion()

  const layerLabel = CORRIDOR_LAYERS.find((l) => l.id === props.layer)?.label ?? ''

  return shell(
    <>
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-2">
          <label htmlFor="forecast-hour" className="font-semibold">
            Forecast hour <span className="tabular-nums">+{hour} h</span>
          </label>
          <output htmlFor="forecast-hour" aria-live="polite" className="font-medium tabular-nums" data-testid="frame-time">
            {frameLabel}
          </output>
          {departureHour !== null && (
            <button type="button" className="font-medium text-teal-700 underline" onClick={() => onHourChange(departureHour)}>
              Departure (+{departureHour} h)
            </button>
          )}
        </div>
        <fieldset>
          <legend className="sr-only">Weather layer</legend>
          <div className="inline-flex rounded-md bg-slate-100 p-0.5">
            {CORRIDOR_LAYERS.map((l) => (
              <label
                key={l.id}
                title={l.label}
                className={`cursor-pointer rounded px-2.5 py-1 font-medium has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-teal-600 ${
                  props.layer === l.id ? 'bg-white text-ink shadow-sm' : 'text-muted hover:text-ink'
                }`}
              >
                <input
                  type="radio"
                  name="corridor-layer"
                  value={l.id}
                  checked={props.layer === l.id}
                  onChange={() => props.onLayerChange(l.id)}
                  className="sr-only"
                  aria-label={l.label}
                />
                {l.short}
              </label>
            ))}
          </div>
        </fieldset>
      </div>

      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
        <div className="flex min-w-[240px] flex-1 items-center gap-2">
          <button
            type="button"
            onClick={() => {
              if (!playing && hour >= LAST_HOUR) onHourChange(0) // replay from hour 0
              setPlaying(!playing)
            }}
            disabled={reducedMotion || unavailable}
            aria-pressed={playing}
            title={reducedMotion ? 'Playback is off because reduced motion is requested' : undefined}
            className="grid size-8 shrink-0 place-items-center rounded-md bg-white ring-1 ring-line hover:bg-slate-50 disabled:opacity-40"
          >
            <span className="sr-only">{playing ? 'Pause forecast playback' : 'Play forecast hours'}</span>
            {playing ? (
              <svg viewBox="0 0 16 16" className="size-3.5 fill-current" aria-hidden><rect x="3" y="2" width="3.5" height="12" /><rect x="9.5" y="2" width="3.5" height="12" /></svg>
            ) : (
              <svg viewBox="0 0 16 16" className="size-3.5 fill-current" aria-hidden><path d="M4 2l10 6-10 6z" /></svg>
            )}
          </button>
          <span className="hidden whitespace-nowrap text-[11px] text-muted tabular-nums sm:inline" aria-hidden>0 h</span>
          <input
            id="forecast-hour"
            type="range"
            min={0}
            max={LAST_HOUR}
            step={1}
            value={hour}
            disabled={unavailable}
            aria-valuetext={`+${hour} hours, ${frameLabel}`}
            onChange={(e) => {
              setPlaying(false)
              onHourChange(Number(e.target.value))
            }}
            className="h-8 w-full min-w-0 accent-teal-600"
          />
          <span className="hidden whitespace-nowrap text-[11px] text-muted tabular-nums sm:inline" aria-hidden>48 h</span>
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 font-medium">
            <input
              type="checkbox"
              checked={props.visible}
              onChange={(e) => props.onVisibleChange(e.target.checked)}
              className="size-4 accent-teal-600"
            />
            Show weather layer
          </label>
          <label className="flex items-center gap-1.5 text-muted">
            Opacity
            <input
              type="range"
              min={0.2}
              max={0.9}
              step={0.05}
              value={props.opacity}
              disabled={!props.visible}
              onChange={(e) => props.onOpacityChange(Number(e.target.value))}
              className="w-20 accent-teal-600"
              aria-label="Weather layer opacity"
            />
          </label>
        </div>
      </div>

      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1" aria-label={`${layerLabel} legend`} role="group">
        <span className="font-semibold">
          {layerLabel}
          {legend.unit ? ` (${legend.unit})` : ''}
        </span>
        <ul className="flex flex-wrap gap-x-2.5 gap-y-0.5">
          {legend.items.map((item) => (
            <li key={item.label} className="flex items-center gap-1">
              <span
                aria-hidden
                className="h-2.5 w-4 rounded-sm ring-1 ring-black/15"
                style={{
                  background: item.unavailable
                    ? `repeating-linear-gradient(135deg, ${item.color} 0 3px, #ffffff 3px 5px)`
                    : item.color,
                }}
              />
              {item.label}
            </li>
          ))}
        </ul>
      </div>

      <p className="mt-1 text-[11px] leading-snug text-muted">
        {isDemo ? <strong className="text-amber-800">Simulated weather, demonstration only. </strong> : null}
        Hour 0 = {formatFrameTime(corridor.forecast_reference_at, zone)}, the current hour when loaded; times in {zone}.{' '}
        {departureHour === null && departureOffset !== null
          ? departureOffset > LAST_HOUR
            ? 'Your departure is after this 48 h view; the corridor is a separate short-term forecast. '
            : 'Your departure is before hour 0 of this view. '
          : ''}
        {corridor.sampling.cell_count} cells of {corridor.sampling.grid_resolution_km.toFixed(0)} km within{' '}
        {corridor.sampling.corridor_half_width_km.toFixed(0)} km of a route; each cell is one forecast grid point, not a
        roadside reading. {corridor.attribution}
        {corridor.retrieved_at ? `, retrieved ${formatFrameTime(corridor.retrieved_at, zone)}` : ''}.
      </p>
      {corridor.weather_status !== 'complete' && (
        <p role="status" className="mt-0.5 text-[11px] font-medium text-amber-800">
          {unavailable
            ? 'Corridor weather is unavailable for every cell; all cells are shown as Unknown.'
            : `Partial coverage: ${corridor.warnings.join(' ')}`}
        </p>
      )}
    </>,
  )
}
