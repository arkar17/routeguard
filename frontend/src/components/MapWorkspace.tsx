import 'maplibre-gl/dist/maplibre-gl.css'

import {
  type ErrorEvent,
  Map as MapLibreMap,
  NavigationControl,
  ScaleControl,
  setWorkerUrl,
} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useEffect, useRef, useState } from 'react'

setWorkerUrl(workerUrl)

// OpenFreeMap: no key, attribution supplied by the style (docs/decisions.md D-15).
const BASEMAP_STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'
const CONTIGUOUS_US_CENTER: [number, number] = [-96, 38.5]

/**
 * Hosts the one MapLibre instance for the app lifetime. Later gates update its
 * sources and layers in place; the map itself is never re-created.
 */
export function MapWorkspace() {
  const containerRef = useRef<HTMLDivElement>(null)
  const [mapError, setMapError] = useState<string | null>(null)

  useEffect(() => {
    if (!containerRef.current) return
    const map = new MapLibreMap({
      container: containerRef.current,
      style: BASEMAP_STYLE_URL,
      center: CONTIGUOUS_US_CENTER,
      zoom: 3.6,
      attributionControl: { compact: true },
    })
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-left')
    map.on('error', (event: ErrorEvent) => {
      // Tile hiccups are transient; only surface failures that stop the style loading.
      if (!map.isStyleLoaded()) setMapError(event.error?.message ?? 'Map failed to load.')
    })
    return () => map.remove()
  }, [])

  return (
    <div className="relative h-full min-h-80 overflow-hidden rounded-lg border border-slate-200 bg-slate-200 shadow-sm">
      <div ref={containerRef} className="absolute inset-0" role="region" aria-label="Route map" />
      {mapError && (
        <div role="alert" className="absolute inset-x-4 top-4 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-700 shadow">
          Basemap unavailable: {mapError}
        </div>
      )}
      <div className="pointer-events-none absolute left-3 top-3 rounded-md bg-white/90 px-3 py-1.5 text-xs text-slate-600 shadow-sm">
        Map ready. Routes and checkpoints appear after planning.
      </div>
    </div>
  )
}
