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
}

type Errors = Partial<Record<'origin' | 'destination' | 'departure' | 'timezone' | 'load', string>>

export function TripPlannerPanel({ onSubmit, isPlanning }: TripPlannerPanelProps) {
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

  return (
    <Panel title="Plan a trip" subtitle="Truck routes with checkpoints and ETAs">
      <form className="space-y-3" noValidate onSubmit={handleSubmit}>
        <LocationSearch
          label="Origin"
          placeholder="e.g. Chicago, IL"
          value={origin}
          onChange={(v) => {
            setOrigin(v)
            setTimezoneOverride(null)
          }}
          error={show('origin')}
        />
        <LocationSearch
          label="Destination"
          placeholder="e.g. Nashville, TN"
          value={destination}
          onChange={setDestination}
          error={show('destination')}
        />

        <fieldset>
          <legend className="text-xs font-medium text-slate-700">Departure (origin local time)</legend>
          <div className="mt-1 grid grid-cols-2 gap-2">
            <label className="sr-only" htmlFor="departure-date">
              Departure date
            </label>
            <input
              id="departure-date"
              type="date"
              value={date}
              onChange={(e) => setDate(e.target.value)}
              className="rounded-md border border-slate-300 px-2 py-2 text-sm"
            />
            <label className="sr-only" htmlFor="departure-time">
              Departure time
            </label>
            <input
              id="departure-time"
              type="time"
              value={time}
              onChange={(e) => setTime(e.target.value)}
              className="rounded-md border border-slate-300 px-2 py-2 text-sm"
            />
          </div>
          {show('departure') && <p className="mt-1 text-[11px] text-rose-600">{errors.departure}</p>}
          <label htmlFor="departure-timezone" className="mt-2 block text-[11px] text-slate-600">
            Time zone{' '}
            {timezone && !timezoneOverride ? (
              <span className="text-slate-400">(from origin)</span>
            ) : timezoneOverride ? (
              <span className="text-amber-600">(manually chosen)</span>
            ) : null}
          </label>
          <select
            id="departure-timezone"
            value={timezone ?? ''}
            onChange={(e) => setTimezoneOverride(e.target.value || null)}
            className="mt-0.5 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
          >
            <option value="">{origin ? 'Not resolved: choose a zone' : 'Select an origin first'}</option>
            {zoneOptions.map((zone) => (
              <option key={zone} value={zone}>
                {zone}
              </option>
            ))}
          </select>
          {show('timezone') && <p className="mt-1 text-[11px] text-rose-600">{errors.timezone}</p>}
        </fieldset>

        <div>
          <label htmlFor="cargo-weight" className="block text-xs font-medium text-slate-700">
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
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
          {show('load') && <p className="mt-1 text-[11px] text-rose-600">{errors.load}</p>}
          {overweight && (
            <p className="mt-1 rounded bg-amber-50 px-2 py-1 text-[11px] text-amber-800" role="status">
              Exceeds the reference truck&apos;s capacity (35,000 lb empty + cargo &gt; 80,000 lb
              gross). Routes will be informational only.
            </p>
          )}
        </div>

        <fieldset>
          <legend className="text-xs font-medium text-slate-700">Checkpoint interval</legend>
          <div className="mt-1 grid grid-cols-3 gap-1" role="radiogroup" aria-label="Checkpoint interval">
            {INTERVALS.map((miles) => (
              <button
                key={miles}
                type="button"
                role="radio"
                aria-checked={interval === miles}
                onClick={() => setCheckpointInterval(miles)}
                className={`rounded-md border py-1.5 text-xs ${
                  interval === miles
                    ? 'border-teal-600 bg-teal-600 text-white'
                    : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'
                }`}
              >
                {miles} mi
              </button>
            ))}
          </div>
        </fieldset>

        <button
          type="submit"
          disabled={isPlanning}
          className="w-full rounded-md bg-teal-600 py-2 text-sm font-medium text-white hover:bg-teal-700 disabled:cursor-wait disabled:opacity-60"
        >
          {isPlanning ? 'Planning routes…' : 'Plan routes'}
        </button>
      </form>
    </Panel>
  )
}
