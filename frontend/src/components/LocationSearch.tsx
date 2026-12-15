import { useId, useState } from 'react'

import { GEOCODE_MIN_CHARS, useGeocode } from '../hooks/useGeocode'
import { ApiError } from '../services/apiClient'
import type { GeocodeResult } from '../types/api'

interface LocationSearchProps {
  label: string
  placeholder: string
  value: GeocodeResult | null
  onChange: (value: GeocodeResult | null) => void
  error?: string
}

/**
 * Accessible combobox (WAI-ARIA 1.2 pattern). Free text is only a search; a location
 * counts as chosen once the user explicitly selects a result. Nothing is auto-selected.
 */
export function LocationSearch({ label, placeholder, value, onChange, error }: LocationSearchProps) {
  const id = useId()
  const listId = `${id}-list`
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const search = useGeocode(text, value === null)
  const results = search.active ? (search.data?.results ?? []) : []

  if (value) {
    return (
      <div>
        <span className="field-label">{label}</span>
        <div className="mt-1 flex items-start justify-between gap-2 rounded-md border border-teal-600/40 bg-teal-50/60 px-3 py-2">
          <div className="min-w-0">
            <p className="flex items-center gap-1.5 truncate text-sm font-semibold text-navy-900">
              <svg viewBox="0 0 16 16" className="size-3.5 shrink-0 text-teal-600" aria-hidden>
                <path d="M3 8.5 6.5 12 13 4.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              <span className="truncate">{value.label}</span>
            </p>
            <p className="text-[11px] text-muted">
              {value.latitude.toFixed(4)}, {value.longitude.toFixed(4)}
              {value.timezone ? ` · ${value.timezone}` : ' · time zone not resolved'}
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              onChange(null)
              setText(value.label)
              setOpen(true)
            }}
            className="min-h-7 shrink-0 rounded px-2 text-xs font-medium text-teal-700 hover:bg-teal-100"
            aria-label={`Change ${label.toLowerCase()}`}
          >
            Change
          </button>
        </div>
      </div>
    )
  }

  const choose = (result: GeocodeResult) => {
    onChange(result)
    setOpen(false)
    setActive(-1)
  }

  let status: string | null = null
  if (text.trim().length > 0 && text.trim().length < GEOCODE_MIN_CHARS) {
    status = `Type at least ${GEOCODE_MIN_CHARS} characters`
  } else if (search.active && (search.isFetching || search.settling)) {
    status = 'Searching…'
  } else if (search.isError) {
    status =
      search.error instanceof ApiError ? search.error.message : 'Location search failed. Try again.'
  } else if (search.active && search.isSuccess && results.length === 0) {
    status = 'No matching locations'
  }

  const showList = open && results.length > 0

  return (
    <div className="relative">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <input
        id={id}
        role="combobox"
        aria-expanded={showList}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={showList && active >= 0 ? `${listId}-${active}` : undefined}
        aria-invalid={Boolean(error)}
        aria-describedby={`${id}-status`}
        autoComplete="off"
        value={text}
        placeholder={placeholder}
        onChange={(e) => {
          setText(e.target.value)
          setOpen(true)
          setActive(-1)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 120)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' && results.length) {
            e.preventDefault()
            setOpen(true)
            setActive((i) => (i + 1) % results.length)
          } else if (e.key === 'ArrowUp' && results.length) {
            e.preventDefault()
            setActive((i) => (i <= 0 ? results.length - 1 : i - 1))
          } else if (e.key === 'Enter' && showList && active >= 0) {
            e.preventDefault()
            const picked = results[active]
            if (picked) choose(picked)
          } else if (e.key === 'Escape') {
            setOpen(false)
          }
        }}
        className="field mt-1"
      />
      {showList && (
        <ul
          id={listId}
          role="listbox"
          aria-label={`${label} suggestions`}
          className="absolute z-30 mt-1 max-h-64 w-full overflow-auto rounded-md border border-line bg-white py-1 shadow-lg"
        >
          {results.map((r, i) => (
            <li
              key={r.id ?? `${r.latitude},${r.longitude}`}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => choose(r)}
              className={`cursor-pointer px-3 py-2 text-sm ${
                i === active ? 'bg-teal-50 text-navy-900' : 'text-ink hover:bg-slate-50'
              }`}
            >
              <span className="block truncate">{r.label}</span>
              <span className="block text-[11px] text-muted">
                {r.result_type}
                {r.timezone ? ` · ${r.timezone}` : ''}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p id={`${id}-status`} className="mt-1 min-h-4 text-[11px]" aria-live="polite">
        {error ? (
          <span className="text-rose-700">{error}</span>
        ) : status ? (
          <span className={search.isError ? 'text-rose-700' : 'text-muted'}>{status}</span>
        ) : text.trim() ? (
          <span className="text-muted">Not selected yet: choose a result from the list</span>
        ) : null}
      </p>
    </div>
  )
}
