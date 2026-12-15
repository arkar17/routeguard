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

import type { PlanResponse } from '../types/api'
import { formatInZone } from '../utils/format'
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
}

declare global {
  interface Window {
    /** Development-only handle for browser verification scripts. */
    __routeguardMap?: MapLibreMap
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

function checkpointFeatures(plan: PlanResponse): FeatureCollection<Point> {
  return {
    type: 'FeatureCollection',
    features: plan.routes.flatMap((route, index) =>
      route.checkpoints
        .filter((c) => !c.is_origin && !c.is_destination)
        .map((c) => ({
          type: 'Feature' as const,
          properties: {
            route_id: route.route_id,
            route_name: route.name,
            color: routeColor(index),
            sequence: c.sequence,
            distance_miles: c.distance_miles,
            eta: c.eta,
          },
          geometry: { type: 'Point' as const, coordinates: [c.longitude, c.latitude] },
        })),
    ),
  }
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

function popupContent(lines: [string, string][], title: string): HTMLElement {
  // Built with DOM nodes (no innerHTML), so labels can never inject markup.
  const root = document.createElement('div')
  root.className = 'text-xs'
  const heading = document.createElement('p')
  heading.className = 'font-semibold text-navy-900'
  heading.textContent = title
  root.append(heading)
  for (const [k, v] of lines) {
    const row = document.createElement('p')
    row.className = 'text-slate-600'
    row.textContent = `${k}: ${v}`
    root.append(row)
  }
  return root
}

/**
 * Hosts the one MapLibre instance for the app lifetime. Plans update GeoJSON sources
 * and paint properties in place; the map is never re-created when state changes.
 */
export function MapWorkspace({ plan, selectedRouteId, showCheckpoints, onSelectRoute }: MapWorkspaceProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const planRef = useRef<PlanResponse | null>(plan)
  const onSelectRef = useRef(onSelectRoute)
  // Last fitted extent; re-applied on container resize until the user moves the map.
  const fitRef = useRef<{ bounds: LngLatBounds; userMoved: boolean } | null>(null)
  const [ready, setReady] = useState(false)
  const [mapError, setMapError] = useState<string | null>(null)

  useEffect(() => {
    planRef.current = plan
    onSelectRef.current = onSelectRoute
  })

  useEffect(() => {
    if (!containerRef.current) return
    const map = new MapLibreMap({
      container: containerRef.current,
      style: BASEMAP_STYLE_URL,
      center: CONTIGUOUS_US_CENTER,
      zoom: 3.6,
      attributionControl: { compact: false },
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
      map.addSource('routes', { type: 'geojson', data: EMPTY })
      map.addSource('checkpoints', { type: 'geojson', data: EMPTY })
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
        id: 'checkpoints-circle',
        type: 'circle',
        source: 'checkpoints',
        filter: ['==', ['get', 'route_id'], NONE],
        paint: {
          'circle-radius': 4,
          'circle-color': '#ffffff',
          'circle-stroke-color': ['get', 'color'],
          'circle-stroke-width': 2,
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

      map.on('click', 'routes-line', (e: MapLayerMouseEvent) => {
        const id = e.features?.[0]?.properties?.route_id
        if (typeof id === 'string') onSelectRef.current(id)
      })
      map.on('click', 'checkpoints-circle', (e: MapLayerMouseEvent) => {
        const f = e.features?.[0]
        const current = planRef.current
        if (!f || f.geometry.type !== 'Point' || !current) return
        const p = f.properties
        new Popup({ closeButton: true, maxWidth: '240px' })
          .setLngLat(f.geometry.coordinates as [number, number])
          .setDOMContent(
            popupContent(
              [
                ['Checkpoint', `#${p.sequence}`],
                ['Distance', `${Number(p.distance_miles).toFixed(1)} mi`],
                ['ETA', formatInZone(String(p.eta), current.departure_timezone)],
                ['Weather', 'analysis pending'],
              ],
              String(p.route_name),
            ),
          )
          .addTo(map)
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

  // Selection and visibility only touch paint/filter/layout properties.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const selected = selectedRouteId ?? NONE
    const isSelected: ExpressionSpecification = ['==', ['get', 'route_id'], selected]
    map.setPaintProperty('routes-line', 'line-width', ['case', isSelected, 6, 3.5])
    map.setPaintProperty('routes-line', 'line-opacity', ['case', isSelected, 1, 0.55])
    map.setPaintProperty('routes-casing', 'line-width', ['case', isSelected, 10, 6])
    map.setLayoutProperty('routes-line', 'line-sort-key', ['case', isSelected, 1, 0])
    map.setLayoutProperty('routes-casing', 'line-sort-key', ['case', isSelected, 1, 0])
    map.setFilter('checkpoints-circle', ['==', ['get', 'route_id'], selected])
    map.setLayoutProperty('checkpoints-circle', 'visibility', showCheckpoints ? 'visible' : 'none')
  }, [ready, selectedRouteId, showCheckpoints])

  return (
    <div className="relative h-full min-h-80 overflow-hidden rounded-lg border border-slate-200 bg-slate-200 shadow-sm">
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
        <div className="pointer-events-none absolute left-3 top-3 rounded-md bg-white/90 px-3 py-1.5 text-xs text-slate-600 shadow-sm">
          Routes and checkpoints appear after planning.
        </div>
      )}
      {plan && (
        <div className="pointer-events-none absolute left-3 top-3 rounded-md bg-white/90 px-3 py-1.5 text-[11px] text-slate-600 shadow-sm">
          <span className="mr-2 inline-block size-2 rounded-full bg-navy-900" aria-hidden /> Origin
          <span className="ml-3 mr-2 inline-block size-2 rounded-full bg-rose-600" aria-hidden /> Destination
          <span className="ml-3">○ Checkpoint (selected route)</span>
        </div>
      )}
    </div>
  )
}
