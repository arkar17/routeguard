import { useState } from 'react'

import type { CheckpointInterval, GeocodeResult, PlanRequest } from '../types/api'
import { tomorrowInZone, US_TIMEZONES } from '../utils/timezones'
import { LocationSearch } from './LocationSearch'
import { Panel } from './Panel'

const INTERVALS: CheckpointInterval[] = [10, 25, 50]
const MAX_LOAD_LB = 200_000
const REFERENCE_CARGO_CAPACITY_LB = 45_000 // 80,000 lb gross − 35,000 lb assumed empty truck

interface TripPlannerPanelProps {
  onSubmit: (request: PlanRequest) => void
  isPlanning: boolean
  /** Demo mode: the form is kept but cannot submit live requests. */
  disabled?: boolean
  /** The server has live providers switched off (hosted demo); the form cannot be used. */
  liveUnavailable?: boolean
  onOpenDemo?: () => void
}

function zoneAbbreviation(zone: string, date: string, time: string): string | null {
  try {
    const instant = new Date(`${date}T${time}:00Z`)
    const part = new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: 'short' })
      .formatToParts(instant)
      .find((p) => p.type === 'timeZoneName')
    return part?.value ?? null
  } catch {
    return null
  }
}

type Errors = Partial<Record<'origin' | 'destination' | 'departure' | 'timezone' | 'load', string>>

export function TripPlannerPanel({
  onSubmit,
  isPlanning,
  disabled = false,
  liveUnavailable = false,
  onOpenDemo,
}: TripPlannerPanelProps) {
  const [origin, setOrigin] = useState<GeocodeResult | null>(null)
  const [destination, setDestination] = useState<GeocodeResult | null>(null)
  const [date, setDate] = useState(() => tomorrowInZone('America/Chicago'))
  const [time, setTime] = useState('08:00')
  const [timezoneOverride, setTimezoneOverride] = useState<string | null>(null)
  const [load, setLoad] = useState('20000')
  const [interval, setCheckpointInterval] = useState<CheckpointInterval>(25)
  const [submitted, setSubmitted] = useState(false)

  // The departure zone follows the origin unless the user explicitly overrides it.
  const timezone = timezoneOverride ?? origin?.timezone ?? null
  const zoneOptions = [...new Set([...(origin?.timezone ? [origin.timezone] : []), ...US_TIMEZONES])]

  const loadValue = Number(load)
  const errors: Errors = {}
  if (!origin) errors.origin = 'Search and select an origin'
  if (!destination) errors.destination = 'Search and select a destination'
  if (
    origin &&
    destination &&
    Math.abs(origin.latitude - destination.latitude) < 1e-4 &&
    Math.abs(origin.longitude - destination.longitude) < 1e-4
  ) {
    errors.destination = 'Destination must differ from the origin'
  }
  if (!date || !time) errors.departure = 'Choose a departure date and time'
  if (!timezone) errors.timezone = 'Choose the departure time zone'
  if (load.trim() === '' || !Number.isFinite(loadValue) || loadValue < 0) {
    errors.load = 'Enter a cargo weight of 0 lb or more'
  } else if (loadValue > MAX_LOAD_LB) {
    errors.load = `Cargo above ${MAX_LOAD_LB.toLocaleString()} lb is not accepted`
  }
  const overweight = !errors.load && loadValue > REFERENCE_CARGO_CAPACITY_LB
  const show = (key: keyof Errors) => (submitted ? errors[key] : undefined)

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    setSubmitted(true)
    if (disabled || isPlanning) return
    if (Object.keys(errors).length > 0 || !origin || !destination || !timezone) return
    onSubmit({
      origin: { label: origin.label, latitude: origin.latitude, longitude: origin.longitude },
      destination: {
        label: destination.label,
        latitude: destination.latitude,
        longitude: destination.longitude,
      },
      departure_local: `${date}T${time}:00`,
      departure_timezone: timezone,
      load_weight_lb: loadValue,
      checkpoint_interval_miles: interval,
    })
  }

  const errorText = (key: keyof Errors, id: string) =>
    show(key) ? (
      <p id={id} className="field-error">
        {errors[key]}
      </p>
    ) : null
  const abbreviation = timezone ? zoneAbbreviation(timezone, date, time) : null

  return (
    <Panel title="Plan a trip" subtitle="Truck routes, checkpoint weather and a recommendation">
      {disabled && (
        <p className="mb-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          Demo mode is showing simulated data. Use &ldquo;Return to live planning&rdquo; above to
          analyse a real trip; your entries are kept.
        </p>
      )}
      {liveUnavailable && !disabled && (
        <div
          role="status"
          data-testid="live-unavailable"
          className="mb-3 space-y-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900"
        >
          <p className="font-semibold">Live planning is turned off on this hosted demo.</p>
          <p>
            Permission to use the routing and weather providers publicly is not yet confirmed, so
            this server makes no routing or weather provider requests. The Demo scenario runs the same risk
            engine on clearly labelled simulated data.
          </p>
          {onOpenDemo && (
            <button
              type="button"
              onClick={onOpenDemo}
              className="min-h-9 rounded-md bg-amber-500 px-3 text-xs font-semibold text-slate-900 hover:bg-amber-400"
            >
              Open Demo scenario
            </button>
          )}
        </div>
      )}
      {/* Hidden (not unmounted) in demo mode so entered trip details are kept. */}
      <form className={`space-y-4 ${disabled ? 'hidden' : ''}`} noValidate onSubmit={handleSubmit} aria-describedby="planner-note">
        <fieldset disabled={disabled || liveUnavailable} className="space-y-4 disabled:opacity-60">
          <LocationSearch
            label="Origin"
            placeholder="City or address, e.g. Chicago, IL"
            value={origin}
            onChange={(v) => {
              setOrigin(v)
              setTimezoneOverride(null)
            }}
            error={show('origin')}
          />
          <LocationSearch
            label="Destination"
            placeholder="City or address, e.g. Nashville, TN"
            value={destination}
            onChange={setDestination}
            error={show('destination')}
          />

          <fieldset>
            <legend className="field-label">Departure (origin local time)</legend>
            <div className="mt-1 grid grid-cols-[1.4fr_1fr] gap-2">
              <div>
                <label className="sr-only" htmlFor="departure-date">
                  Departure date
                </label>
                <input
                  id="departure-date"
                  type="date"
                  value={date}
                  onChange={(e) => setDate(e.target.value)}
                  aria-invalid={Boolean(show('departure'))}
                  aria-describedby={show('departure') ? 'departure-error' : undefined}
                  className="field px-2"
                />
              </div>
              <div>
                <label className="sr-only" htmlFor="departure-time">
                  Departure time
                </label>
                <input
                  id="departure-time"
                  type="time"
                  value={time}
                  onChange={(e) => setTime(e.target.value)}
                  aria-invalid={Boolean(show('departure'))}
                  className="field px-2"
                />
              </div>
            </div>
            {errorText('departure', 'departure-error')}
            <label htmlFor="departure-timezone" className="mt-2 flex items-center justify-between text-xs text-muted">
              <span>
                Time zone{' '}
                {timezone && !timezoneOverride ? (
                  <span>(from origin)</span>
                ) : timezoneOverride ? (
                  <span className="font-medium text-amber-800">(manually chosen)</span>
                ) : null}
              </span>
              {abbreviation && <span className="chip bg-slate-100 text-ink">{abbreviation}</span>}
            </label>
            <select
              id="departure-timezone"
              value={timezone ?? ''}
              onChange={(e) => setTimezoneOverride(e.target.value || null)}
              aria-invalid={Boolean(show('timezone'))}
              aria-describedby={show('timezone') ? 'timezone-error' : 'timezone-hint'}
              className="field mt-1 py-1.5"
            >
              <option value="">{origin ? 'Not resolved: choose a zone' : 'Select an origin first'}</option>
              {zoneOptions.map((zone) => (
                <option key={zone} value={zone}>
                  {zone}
                </option>
              ))}
            </select>
            {errorText('timezone', 'timezone-error') ?? (
              <p id="timezone-hint" className="mt-1 text-[11px] text-muted">
                Times are read in this zone, not your device&apos;s.
              </p>
            )}
          </fieldset>

          <div>
            <label htmlFor="cargo-weight" className="field-label">
              Cargo weight (lb)
            </label>
            <input
              id="cargo-weight"
              type="number"
              inputMode="numeric"
              min={0}
              step={100}
              value={load}
              onChange={(e) => setLoad(e.target.value)}
              aria-invalid={Boolean(show('load'))}
              aria-describedby={show('load') ? 'load-error' : undefined}
              className="field mt-1"
            />
            {errorText('load', 'load-error')}
            {overweight && (
              <p className="mt-1.5 rounded-md bg-amber-50 px-2 py-1.5 text-xs text-amber-900" role="status">
                Exceeds the reference truck (35,000 lb empty + cargo &gt; 80,000 lb gross). Routes
                will be shown for information but not recommended.
              </p>
            )}
          </div>

          <fieldset>
            <legend className="field-label">Checkpoint interval</legend>
            <div className="mt-1 grid grid-cols-3 rounded-md border border-line bg-slate-50 p-0.5" role="radiogroup" aria-label="Checkpoint interval">
              {INTERVALS.map((miles) => (
                <button
                  key={miles}
                  type="button"
                  role="radio"
                  aria-checked={interval === miles}
                  onClick={() => setCheckpointInterval(miles)}
                  className={`min-h-9 rounded text-sm font-medium transition-colors ${
                    interval === miles ? 'bg-white text-teal-700 shadow-xs ring-1 ring-line' : 'text-muted hover:text-ink'
                  }`}
                >
                  {miles} mi
                </button>
              ))}
            </div>
          </fieldset>

          <details className="group rounded-md border border-line bg-slate-50 px-3 py-2 text-xs text-muted">
            <summary className="cursor-pointer font-medium text-ink marker:text-slate-400">
              Reference vehicle assumptions
            </summary>
            <ul className="mt-2 list-disc space-y-0.5 pl-4">
              <li>Tractor-trailer, 5 axles, 1 trailer, commercial</li>
              <li>35,000 lb empty; 80,000 lb gross limit (up to 45,000 lb cargo)</li>
              <li>Routing weight = empty + cargo; wind rules use cargo only</li>
              <li>Driver rest breaks are not modelled</li>
            </ul>
          </details>
        </fieldset>

        <button
          type="submit"
          disabled={isPlanning || disabled || liveUnavailable}
          aria-busy={isPlanning}
          className="flex min-h-10 w-full items-center justify-center gap-2 rounded-md bg-teal-600 text-sm font-semibold text-white shadow-xs hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-400"
        >
          {isPlanning && (
            <span className="size-3.5 animate-spin rounded-full border-2 border-white border-t-transparent" aria-hidden />
          )}
          {isPlanning ? 'Analyzing…' : 'Analyze routes'}
        </button>
        <p id="planner-note" className="text-[11px] text-muted">
          Live mode requests real TomTom truck routes and live weather forecasts.
        </p>
      </form>
    </Panel>
  )
}
