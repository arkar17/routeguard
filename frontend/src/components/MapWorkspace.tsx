import 'maplibre-gl/dist/maplibre-gl.css'

import type { FeatureCollection, LineString, Point } from 'geojson'
import {
  type ErrorEvent,
  type ExpressionSpecification,
  type GeoJSONSource,
  LngLatBounds,
  Map as MapLibreMap,
  type MapLayerMouseEvent,
  NavigationControl,
  Popup,
  ScaleControl,
  setWorkerUrl,
} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useEffect, useRef, useState } from 'react'

import type { Checkpoint, CorridorResponse, PlannedRoute, PlanResponse } from '../types/api'
import { CORRIDOR_LAYERS, type CorridorLayer, cellColor, cellValue, formatLayerValue } from '../utils/corridorStyle'
import { formatFrameTime, formatInZone } from '../utils/format'
import { RISK_ORDER, RISK_STYLE, riskLabel } from '../utils/riskStyle'
import { routeColor } from '../utils/routeStyle'

setWorkerUrl(workerUrl)

// OpenFreeMap: no key, attribution supplied by the style (docs/decisions.md D-15).
const BASEMAP_STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'
const CONTIGUOUS_US_CENTER: [number, number] = [-96, 38.5]
const NONE = '__none__'

interface MapWorkspaceProps {
  plan: PlanResponse | null
  selectedRouteId: string | null
  showCheckpoints: boolean
  onSelectRoute: (routeId: string) => void
  onToggleCheckpoints: (show: boolean) => void
  /** Corridor forecast for this plan only (the caller guarantees it belongs to `plan`). */
  corridor?: CorridorResponse
  corridorHour: number
  corridorLayer: CorridorLayer
  corridorVisible: boolean
  corridorOpacity: number
}

declare global {
  interface Window {
    /** Development-only handle for browser verification scripts. */
    __routeguardMap?: MapLibreMap
    /** Development-only: duration of the last corridor feature-state update (ms). */
    __routeguardCorridorUpdateMs?: number
  }
}

const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] }

function routeFeatures(plan: PlanResponse): FeatureCollection<LineString> {
  return {
    type: 'FeatureCollection',
    features: plan.routes.map((route, index) => ({
      type: 'Feature',
      id: index,
      properties: { route_id: route.route_id, name: route.name, color: routeColor(index) },
      geometry: route.geometry,
    })),
  }
}

function riskOf(c: Checkpoint) {
  return c.risk?.combined ?? 'unknown'
}

function checkpointFeatures(plan: PlanResponse): FeatureCollection<Point> {
  return {
    type: 'FeatureCollection',
    features: plan.routes.flatMap((route) =>
      route.checkpoints.map((c) => ({
        type: 'Feature' as const,
        properties: {
          route_id: route.route_id,
          sequence: c.sequence,
          risk: riskOf(c),
          risk_color: RISK_STYLE[riskOf(c)].color,
        },
        geometry: { type: 'Point' as const, coordinates: [c.longitude, c.latitude] },
      })),
    ),
  }
}

/**
 * Risk-coloured road stretches for one route: each checkpoint's midpoint-to-midpoint
 * exposure interval, built from the route geometry (never straight checkpoint links).
 */
function riskSegmentFeatures(route: PlannedRoute | undefined): FeatureCollection<LineString> {
  if (!route || !route.risk_summary) return { type: 'FeatureCollection', features: [] }
  const coords = route.geometry.coordinates
  return {
    type: 'FeatureCollection',
    features: route.checkpoints.flatMap((c) => {
      const seg = c.segment
      if (!seg || seg.end_m - seg.start_m <= 0) return []
      const line = [seg.start, ...coords.slice(seg.vertex_range[0], seg.vertex_range[1]), seg.end]
      return [
        {
          type: 'Feature' as const,
          properties: { risk: riskOf(c), risk_color: RISK_STYLE[riskOf(c)].color },
          geometry: { type: 'LineString' as const, coordinates: line },
        },
      ]
    }),
  }
}

function fmt(value: number | null | undefined, digits: number, unit: string): string {
  return value == null ? 'Unavailable' : `${value.toFixed(digits)} ${unit}`
}

function clock(iso: string, zone: string): string {
  return new Intl.DateTimeFormat('en-US', { timeZone: zone, hour: 'numeric', minute: '2-digit' }).format(new Date(iso))
}

/** Popup built from DOM nodes with textContent only: no HTML string is ever injected. */
function checkpointPopup(route: PlannedRoute, c: Checkpoint, zone: string, simulated: boolean): HTMLElement {
  const el = (tag: string, className: string, text?: string) => {
    const node = document.createElement(tag)
    node.className = className
    if (text != null) node.textContent = text
    return node
  }
  const root = el('div', 'w-60 text-xs text-ink')
  const place = c.is_origin ? ' · origin' : c.is_destination ? ' · destination' : ''
  root.append(el('p', 'pr-4 font-semibold text-navy-900', `${route.name} · Checkpoint #${c.sequence}${place}`))
  root.append(el('p', 'text-muted', `${c.distance_miles.toFixed(1)} mi · ETA ${formatInZone(c.eta, zone)}`))
  if (simulated) root.append(el('p', 'mt-1 font-semibold text-amber-800', 'Simulated weather — demonstration only'))

  if (!c.weather || !c.risk) {
    root.append(el('p', 'mt-2 text-muted', 'Weather not analysed'))
    return root
  }
  const w = c.weather
  const risk = c.risk
  const style = RISK_STYLE[risk.combined]
  const head = el('p', 'mt-2 flex flex-wrap items-center gap-1.5')
  const badge = el('span', 'inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 font-semibold')
  badge.style.background = style.tint
  badge.style.color = style.ink
  const dot = el('span', 'size-2 rounded-full')
  dot.style.background = style.color
  badge.append(dot, document.createTextNode(`${style.label} risk`))
  head.append(badge)
  if (risk.combined !== 'low' && risk.combined !== 'unknown' && risk.dominant_hazards.length) {
    head.append(el('span', 'text-muted', `from ${risk.dominant_hazards.join(' + ')}`))
  }
  root.append(head)

  const table = el('dl', 'mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5')
  const row = (k: string, v: string, note?: string) => {
    table.append(el('dt', 'text-muted', k))
    const dd = el('dd', 'tabular-nums', v)
    if (note) dd.append(el('span', 'ml-1 text-[10px] text-muted', note))
    table.append(dd)
  }
  row('Sustained wind', fmt(w.wind_speed_mph, 0, 'mph'), w.wind_speed_mph != null ? riskLabel(risk.wind) : undefined)
  row('Gusts', fmt(w.wind_gust_mph, 0, 'mph'), w.wind_gust_mph != null ? 'info only' : undefined)
  row('Rainfall', fmt(w.rain_inches_per_hour, 2, 'in/h'), w.rain_inches_per_hour != null ? riskLabel(risk.rain) : undefined)
  row('Snowfall', fmt(w.snowfall_inches_per_hour, 2, 'in/h'), w.snowfall_inches_per_hour != null ? riskLabel(risk.snow) : undefined)
  const interval = w.match.precipitation_interval
  if (interval) row('Forecast hour', `${clock(interval[0], zone)}–${clock(interval[1], zone)}`)
  root.append(table)

  if (risk.escalation_reason) {
    root.append(
      el('p', 'mt-2 rounded bg-rose-50 px-1.5 py-1 text-rose-900', `Cargo rule: ${risk.escalation_reason} (wind alone: ${riskLabel(risk.wind_base)}).`),
    )
  }
  if (!w.complete) {
    root.append(
      el('p', 'mt-2 rounded bg-slate-100 px-1.5 py-1', `Missing: ${w.missing.join(', ')}. Combined risk ${riskLabel(risk.combined)}, never assumed Low.`),
    )
  }
  return root
}

function endpointFeatures(plan: PlanResponse): FeatureCollection<Point> {
  const first = plan.routes[0]?.geometry.coordinates
  if (!first || first.length < 2) return { type: 'FeatureCollection', features: [] }
  const start = first[0]!
  const end = first[first.length - 1]!
  return {
    type: 'FeatureCollection',
    features: [
      { type: 'Feature', properties: { kind: 'origin', label: plan.origin.label }, geometry: { type: 'Point', coordinates: start } },
      { type: 'Feature', properties: { kind: 'destination', label: plan.destination.label }, geometry: { type: 'Point', coordinates: end } },
    ],
  }
}

/**
 * Hosts the one MapLibre instance for the app lifetime. Plans update GeoJSON sources
 * and paint properties in place; the map is never re-created when state changes.
 */
function corridorPopup(corridor: CorridorResponse, index: number, hour: number, timeZone: string): HTMLElement {
  const cell = corridor.cells[index]!
  const root = document.createElement('div')
  root.className = 'space-y-1 text-xs text-ink'
  const add = (tag: string, text: string, className = '') => {
    const el = document.createElement(tag)
    el.textContent = text
    if (className) el.className = className
    root.append(el)
    return el
  }
  add('p', 'Corridor forecast cell', 'font-semibold text-sm')
  add(
    'p',
    `+${hour} h · ${formatFrameTime(corridor.frame_times[hour] ?? corridor.forecast_reference_at, timeZone)}`,
    'text-muted',
  )
  if (corridor.mode === 'demo') add('p', 'Simulated Data — Demonstration Only', 'font-semibold text-amber-800')
  const dl = document.createElement('dl')
  dl.className = 'grid grid-cols-[auto_1fr] gap-x-3'
  for (const layer of CORRIDOR_LAYERS) {
    const dt = document.createElement('dt')
    dt.className = 'text-muted'
    dt.textContent = layer.label
    const dd = document.createElement('dd')
    dd.className = 'font-medium'
    dd.textContent = formatLayerValue(layer.id, cellValue(cell, layer.id, hour))
    dl.append(dt, dd)
  }
  root.append(dl)
  add(
    'p',
    'Weather in this ~' +
      `${corridor.sampling.grid_resolution_km.toFixed(0)} km cell at the selected hour. ` +
      'This is not checkpoint ETA risk and does not affect the recommendation.',
    'text-[11px] text-muted',
  )
  return root
}

export function MapWorkspace({
  plan,
  selectedRouteId,
  showCheckpoints,
  onSelectRoute,
  onToggleCheckpoints,
  corridor,
  corridorHour,
  corridorLayer,
  corridorVisible,
  corridorOpacity,
}: MapWorkspaceProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const planRef = useRef<PlanResponse | null>(plan)
  const onSelectRef = useRef(onSelectRoute)
  // Last fitted extent; re-applied on container resize until the user moves the map.
  const fitRef = useRef<{ bounds: LngLatBounds; userMoved: boolean } | null>(null)
  const popupRef = useRef<Popup | null>(null)
  const corridorRef = useRef({ corridor, hour: corridorHour })
  const cellPopupRef = useRef<Popup | null>(null)
  const [ready, setReady] = useState(false)
  const [mapError, setMapError] = useState<string | null>(null)

  useEffect(() => {
    planRef.current = plan
    onSelectRef.current = onSelectRoute
    corridorRef.current = { corridor, hour: corridorHour }
  })

  useEffect(() => {
    if (!containerRef.current) return
    const map = new MapLibreMap({
      container: containerRef.current,
      style: BASEMAP_STYLE_URL,
      center: CONTIGUOUS_US_CENTER,
      zoom: 3.6,
      attributionControl: { compact: false },
      // On phones, one-finger drags scroll the page; two fingers move the map.
      cooperativeGestures: window.matchMedia('(max-width: 767px)').matches,
    })
    mapRef.current = map
    if (import.meta.env.DEV) window.__routeguardMap = map
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-left')
    map.on('error', (event: ErrorEvent) => {
      // Tile hiccups are transient; only surface failures that stop the style loading.
      if (!map.isStyleLoaded()) setMapError(event.error?.message ?? 'Map failed to load.')
    })

    map.on('resize', () => {
      const fit = fitRef.current
      if (fit && !fit.userMoved) map.fitBounds(fit.bounds, { padding: 48, duration: 0 })
    })
    for (const event of ['dragstart', 'zoomstart', 'rotatestart'] as const) {
      map.on(event, (e) => {
        if ('originalEvent' in e && e.originalEvent && fitRef.current) fitRef.current.userMoved = true
      })
    }

    map.on('load', () => {
      // Corridor weather goes first so every route, checkpoint and marker layer is above it.
      // Cells are static polygons; colours come from feature-state, so changing the hour or
      // layer never re-uploads geometry.
      map.addSource('corridor', { type: 'geojson', data: EMPTY })
      map.addLayer({
        id: 'corridor-fill',
        type: 'fill',
        source: 'corridor',
        paint: {
          'fill-color': ['coalesce', ['feature-state', 'color'], 'rgba(0,0,0,0)'],
          'fill-opacity': 0.55,
          'fill-antialias': false,
        },
      })
      map.addLayer({
        id: 'corridor-unknown',
        type: 'line',
        source: 'corridor',
        paint: {
          'line-color': '#4b5763',
          'line-width': 1,
          'line-dasharray': [2, 2],
          'line-opacity': ['case', ['boolean', ['feature-state', 'unknown'], false], 0.8, 0],
        },
      })
      map.addSource('routes', { type: 'geojson', data: EMPTY })
      map.addSource('checkpoints', { type: 'geojson', data: EMPTY })
      map.addSource('risk-segments', { type: 'geojson', data: EMPTY })
      map.addSource('endpoints', { type: 'geojson', data: EMPTY })
      map.addLayer({
        id: 'routes-casing',
        type: 'line',
        source: 'routes',
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: { 'line-color': '#ffffff', 'line-width': 7, 'line-opacity': 0.9 },
      })
      map.addLayer({
        id: 'routes-line',
        type: 'line',
        source: 'routes',
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: { 'line-color': ['get', 'color'], 'line-width': 4, 'line-opacity': 0.9 },
      })
      map.addLayer({
        id: 'routes-label',
        type: 'symbol',
        source: 'routes',
        layout: {
          'symbol-placement': 'line',
          'symbol-spacing': 320,
          'text-field': ['get', 'name'],
          'text-font': ['Noto Sans Bold'],
          'text-size': 12,
        },
        paint: { 'text-color': ['get', 'color'], 'text-halo-color': '#ffffff', 'text-halo-width': 2 },
      })
      // Selected route only: weather risk drawn inside the route's identity-coloured line.
      map.addLayer({
        id: 'risk-segments',
        type: 'line',
        source: 'risk-segments',
        layout: { 'line-join': 'round', 'line-cap': 'butt' },
        paint: { 'line-color': ['get', 'risk_color'], 'line-width': 3.5 },
      })
      map.addLayer({
        id: 'checkpoints-circle',
        type: 'circle',
        source: 'checkpoints',
        filter: ['==', ['get', 'route_id'], NONE],
        paint: {
          'circle-radius': 5.5,
          'circle-color': ['get', 'risk_color'],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 1.5,
        },
      })
      map.addLayer({
        id: 'endpoints-circle',
        type: 'circle',
        source: 'endpoints',
        paint: {
          'circle-radius': 7,
          'circle-color': ['match', ['get', 'kind'], 'origin', '#0b1f3a', '#e11d48'],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
        },
      })

      map.moveLayer('routes-label') // route names above risk segments and checkpoints

      map.on('click', 'routes-line', (e: MapLayerMouseEvent) => {
        const id = e.features?.[0]?.properties?.route_id
        if (typeof id === 'string') onSelectRef.current(id)
      })
      map.on('click', 'checkpoints-circle', (e: MapLayerMouseEvent) => {
        const f = e.features?.[0]
        const current = planRef.current
        if (!f || f.geometry.type !== 'Point' || !current) return
        // Look the checkpoint up in the typed plan rather than trusting flattened properties.
        const route = current.routes.find((r) => r.route_id === f.properties.route_id)
        const cp = route?.checkpoints.find((c) => c.sequence === Number(f.properties.sequence))
        if (!route || !cp) return
        popupRef.current?.remove()
        popupRef.current = new Popup({ closeButton: true, maxWidth: '280px' })
          .setLngLat(f.geometry.coordinates as [number, number])
          .setDOMContent(checkpointPopup(route, cp, current.departure_timezone, current.mode === 'demo'))
          .addTo(map)
      })
      // Corridor cell details, unless the click was on a route or checkpoint.
      map.on('click', 'corridor-fill', (e: MapLayerMouseEvent) => {
        const { corridor: data, hour } = corridorRef.current
        const id = e.features?.[0]?.id
        if (!data || typeof id !== 'number' || !data.cells[id]) return
        const above = map.queryRenderedFeatures(e.point, { layers: ['checkpoints-circle', 'routes-line', 'endpoints-circle'] })
        if (above.length) return
        popupRef.current?.remove()
        popupRef.current = new Popup({ closeButton: true, maxWidth: '260px' })
          .setLngLat(e.lngLat)
          .setDOMContent(corridorPopup(data, id, hour, planRef.current?.departure_timezone ?? 'UTC'))
          .addTo(map)
        cellPopupRef.current = popupRef.current
      })
      for (const layer of ['routes-line', 'checkpoints-circle']) {
        map.on('mouseenter', layer, () => (map.getCanvas().style.cursor = 'pointer'))
        map.on('mouseleave', layer, () => (map.getCanvas().style.cursor = ''))
      }
      setReady(true)
    })

    return () => {
      mapRef.current = null
      if (import.meta.env.DEV) delete window.__routeguardMap
      map.remove()
    }
  }, [])

  // New plan: replace source data and fit the view. The map instance is reused.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    popupRef.current?.remove()
    ;(map.getSource('routes') as GeoJSONSource).setData(plan ? routeFeatures(plan) : EMPTY)
    ;(map.getSource('checkpoints') as GeoJSONSource).setData(plan ? checkpointFeatures(plan) : EMPTY)
    ;(map.getSource('endpoints') as GeoJSONSource).setData(plan ? endpointFeatures(plan) : EMPTY)
    if (plan?.routes.length) {
      const bounds = new LngLatBounds()
      for (const route of plan.routes) for (const c of route.geometry.coordinates) bounds.extend(c)
      fitRef.current = { bounds, userMoved: false }
      map.fitBounds(bounds, { padding: 48, duration: 600 })
    } else {
      fitRef.current = null
    }
  }, [ready, plan])

  // New corridor dataset: replace the cell polygons once and clear old cell state.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    map.removeFeatureState({ source: 'corridor' })
    ;(map.getSource('corridor') as GeoJSONSource).setData(corridor ? corridor.geometry : EMPTY)
  }, [ready, corridor])

  // Hour or layer change: only feature-state colours change (no geometry, no request).
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    // A cell popup describes one hour; close it rather than show stale values.
    cellPopupRef.current?.remove()
    cellPopupRef.current = null
    if (!corridor) return
    const started = performance.now()
    corridor.cells.forEach((cell, id) => {
      const value = cellValue(cell, corridorLayer, corridorHour)
      map.setFeatureState({ source: 'corridor', id }, { color: cellColor(corridorLayer, value), unknown: value === null })
    })
    if (import.meta.env.DEV) window.__routeguardCorridorUpdateMs = performance.now() - started
  }, [ready, corridor, corridorHour, corridorLayer])

  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const visibility = corridorVisible ? 'visible' : 'none'
    map.setLayoutProperty('corridor-fill', 'visibility', visibility)
    map.setLayoutProperty('corridor-unknown', 'visibility', visibility)
    map.setPaintProperty('corridor-fill', 'fill-opacity', corridorOpacity)
  }, [ready, corridorVisible, corridorOpacity])

  // Selection and visibility only touch paint/filter/layout properties.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const selected = selectedRouteId ?? NONE
    const isSelected: ExpressionSpecification = ['==', ['get', 'route_id'], selected]
    // Selected: identity-coloured band with the risk line inside it. Others: thin, muted.
    map.setPaintProperty('routes-line', 'line-width', ['case', isSelected, 8, 3.5])
    map.setPaintProperty('routes-line', 'line-opacity', ['case', isSelected, 1, 0.6])
    map.setPaintProperty('routes-casing', 'line-width', ['case', isSelected, 12, 6])
    map.setLayoutProperty('routes-line', 'line-sort-key', ['case', isSelected, 1, 0])
    map.setLayoutProperty('routes-casing', 'line-sort-key', ['case', isSelected, 1, 0])
    map.setFilter('checkpoints-circle', ['==', ['get', 'route_id'], selected])
    map.setLayoutProperty('checkpoints-circle', 'visibility', showCheckpoints ? 'visible' : 'none')
    map.setLayoutProperty('risk-segments', 'visibility', showCheckpoints ? 'visible' : 'none')
    const route = plan?.routes.find((r) => r.route_id === selectedRouteId)
    ;(map.getSource('risk-segments') as GeoJSONSource).setData(riskSegmentFeatures(route))
  }, [ready, plan, selectedRouteId, showCheckpoints])

  const fitAll = () => {
    const map = mapRef.current
    const fit = fitRef.current
    if (!map || !fit) return
    fit.userMoved = false
    map.fitBounds(fit.bounds, { padding: 48, duration: 400 })
  }
  const hasWeather = Boolean(plan && plan.weather_status !== 'not_requested')

  return (
    <div className="relative h-full min-h-80 overflow-hidden rounded-lg border border-line bg-slate-200 shadow-xs">
      {/* maplibre-gl.css sets `.maplibregl-map { position: relative }`, which would override
          `absolute` on the map element itself and collapse it to 0 px. The map therefore mounts
          into a full-size child of an absolutely positioned wrapper. */}
      <div className="absolute inset-0">
        <div ref={containerRef} className="h-full w-full" role="region" aria-label="Route map" />
      </div>
      {mapError && (
        <div role="alert" className="absolute inset-x-4 top-4 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-700 shadow">
          Basemap unavailable: {mapError}
        </div>
      )}
      {!plan && (
        <div className="pointer-events-none absolute left-3 top-3 rounded-md bg-white/95 px-3 py-1.5 text-xs text-muted shadow-sm">
          Routes and checkpoints appear after analysis.
        </div>
      )}
      {plan?.mode === 'demo' && (
        <div className="pointer-events-none absolute top-0 right-12 left-0 truncate rounded-br-md bg-amber-300/95 py-1 pl-3 text-[11px] font-semibold uppercase tracking-wide text-navy-950">
          Simulated Data — Demonstration Only<span className="hidden sm:inline"> · illustrative geometry</span>
        </div>
      )}
      {plan && (
        <div className={`absolute left-3 flex flex-col gap-1.5 ${plan.mode === 'demo' ? 'top-9' : 'top-3'}`}>
          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={fitAll}
              className="min-h-8 rounded-md bg-white px-2.5 text-xs font-medium text-ink shadow-sm ring-1 ring-black/5 hover:bg-slate-50"
            >
              Fit routes
            </button>
            <button
              type="button"
              aria-pressed={showCheckpoints}
              onClick={() => onToggleCheckpoints(!showCheckpoints)}
              className={`min-h-8 rounded-md px-2.5 text-xs font-medium shadow-sm ring-1 ring-black/5 ${
                showCheckpoints ? 'bg-navy-900 text-white' : 'bg-white text-ink hover:bg-slate-50'
              }`}
            >
              Checkpoint risk {showCheckpoints ? 'on' : 'off'}
            </button>
          </div>
          <div className="flex w-fit items-center gap-3 rounded-md bg-white/95 px-2.5 py-1 text-[11px] text-ink shadow-sm">
            <span className="flex items-center gap-1.5">
              <span className="size-2.5 rounded-full bg-navy-900 ring-2 ring-white" aria-hidden />
              Origin
            </span>
            <span className="flex items-center gap-1.5">
              <span className="size-2.5 rounded-full bg-rose-600 ring-2 ring-white" aria-hidden />
              Destination
            </span>
          </div>
        </div>
      )}
      {plan && showCheckpoints && hasWeather && (
        <details
          open
          className="absolute bottom-8 left-3 max-w-[calc(100%-1.5rem)] rounded-md bg-white/95 px-2.5 py-1.5 text-[11px] text-ink shadow-sm"
        >
          <summary className="cursor-pointer font-semibold">Checkpoint risk at ETA (selected route)</summary>
          <ul className="mt-1 grid grid-cols-3 gap-x-3 gap-y-0.5" aria-label="Checkpoint risk legend">
            {RISK_ORDER.map((c) => (
              <li key={c} className="flex items-center gap-1.5">
                <span className="size-2.5 rounded-full ring-1 ring-white" style={{ background: RISK_STYLE[c].color }} aria-hidden />
                {RISK_STYLE[c].label}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
