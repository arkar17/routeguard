import { expect, type Page, test as base } from '@playwright/test'

import type { CorridorResponse, PlanResponse } from '../src/types/api'

// Fetched once per run (the demo endpoint is rate limited like production).
const cache = new Map<string, Promise<unknown>>()
function fetchOnce<T>(page: Page, path: string): Promise<T> {
  if (!cache.has(path)) {
    cache.set(
      path,
      page.request.get(`http://127.0.0.1:8000${path}`).then(async (res) => {
        expect(res.status(), path).toBe(200)
        return res.json()
      }),
    )
  }
  return cache.get(path) as Promise<T>
}

/** Synthetic live-shaped response: the demo scenario relabelled for a mocked live journey.
 * Each call is a distinct trip (new trip_id), as a real re-analysis would be. */
export async function syntheticLivePlan(page: Page, scenario = 'mixed-risk'): Promise<PlanResponse> {
  const body = structuredClone(await fetchOnce<PlanResponse>(page, `/api/demo/scenario?name=${scenario}`))
  return { ...body, trip_id: crypto.randomUUID(), mode: 'live', demo: undefined, disclaimer: 'Test fixture (synthetic).' }
}

/** Synthetic live-shaped corridor: the demo corridor relabelled (test only). */
export async function syntheticLiveCorridor(page: Page, attribution = 'Test fixture corridor (synthetic)'): Promise<CorridorResponse> {
  const body = structuredClone(await fetchOnce<CorridorResponse>(page, '/api/demo/corridor?name=mixed-risk'))
  return { ...body, mode: 'live', retrieved_at: body.forecast_reference_at, attribution }
}

/** Colour currently applied to each corridor cell (feature-state), via the dev-only map handle. */
export async function corridorColors(page: Page): Promise<(string | null)[]> {
  return page.evaluate(() => {
    const map = window.__routeguardMap!
    const n = map.querySourceFeatures('corridor').reduce((m, f) => Math.max(m, Number(f.id) + 1), 0)
    return Array.from({ length: n }, (_, id) => (map.getFeatureState({ source: 'corridor', id }).color as string) ?? null)
  })
}

/** CI: no dependency on the public tile service. A background-only style with empty glyphs
 * keeps MapLibre (and every app layer drawn above the basemap) fully functional. */
export const OFFLINE_BASEMAP = Boolean(process.env.E2E_OFFLINE_BASEMAP)
const OFFLINE_STYLE = {
  version: 8,
  glyphs: 'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf',
  sources: {},
  layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#eef1f3' } }],
}
async function installOfflineBasemap(page: Page) {
  await page.route('https://tiles.openfreemap.org/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.startsWith('/styles/')) return route.fulfill({ json: OFFLINE_STYLE })
    if (path.startsWith('/fonts/')) return route.fulfill({ status: 200, contentType: 'application/x-protobuf', body: Buffer.alloc(0) })
    return route.fulfill({ status: 404 })
  })
}

export const test = base.extend<{ external: string[] }>({
  // Records any request leaving localhost (basemap tiles excepted) and forbids
  // unmocked live planning/geocoding, so no test can consume provider quota.
  external: async ({ page }, provide) => {
    const external: string[] = []
    page.on('request', (r) => {
      const url = new URL(r.url())
      if (!['localhost', '127.0.0.1'].includes(url.hostname) && url.hostname !== 'tiles.openfreemap.org') {
        external.push(url.hostname)
      }
    })
    if (OFFLINE_BASEMAP) await installOfflineBasemap(page)
    await page.route('**/api/trips/plan', (r) => r.fulfill({ status: 599, body: 'unmocked live plan' }))
    await page.route('**/api/geocode**', (r) => r.fulfill({ status: 599, body: 'unmocked geocode' }))
    await page.route('**/api/weather/corridor', (r) => r.fulfill({ status: 599, body: 'unmocked corridor' }))
    await provide(external)
    expect(external.filter((h) => /tomtom|open-meteo|weatherapi/.test(h))).toEqual([])
  },
})

export function mockGeocode(page: Page) {
  return page.route('**/api/geocode**', (route) => {
    const q = new URL(route.request().url()).searchParams.get('q') ?? ''
    const chicago = q.toLowerCase().startsWith('chi')
    return route.fulfill({
      json: {
        query: q,
        results: [
          {
            id: chicago ? 'chi' : 'nash',
            label: chicago ? 'Chicago, IL' : 'Nashville, TN',
            latitude: chicago ? 41.85 : 36.17,
            longitude: chicago ? -87.65 : -86.78,
            country_code: 'US',
            country: 'United States',
            region: null,
            municipality: null,
            result_type: 'Municipality',
            confidence: 1,
            timezone: 'America/Chicago',
          },
        ],
      },
    })
  })
}

export async function pickLocation(page: Page, label: 'Origin' | 'Destination', text: string) {
  await page.getByLabel(label, { exact: true }).fill(text)
  await page.getByRole('listbox', { name: `${label} suggestions` }).getByRole('option').first().click()
}

/** Screen position of a rendered checkpoint of a route with a given risk (dev-only map handle). */
export async function checkpointPoint(page: Page, routeId: string, risk: string) {
  return page.evaluate(
    ([rid, level]) => {
      const map = window.__routeguardMap!
      const f = map
        .queryRenderedFeatures({ layers: ['checkpoints-circle'] })
        .find((x) => x.properties.route_id === rid && x.properties.risk === level)
      if (!f || f.geometry.type !== 'Point') return null
      const p = map.project(f.geometry.coordinates as [number, number])
      const r = map.getCanvas().getBoundingClientRect()
      return { x: p.x + r.left, y: p.y + r.top }
    },
    [routeId, risk] as const,
  )
}

export async function renderedRisks(page: Page): Promise<string[]> {
  return page.evaluate(() => [
    ...new Set(
      window.__routeguardMap!.queryRenderedFeatures({ layers: ['checkpoints-circle'] }).map((f) => String(f.properties.risk)),
    ),
  ])
}

export async function waitForMapIdle(page: Page) {
  await page.waitForFunction(() => {
    const m = window.__routeguardMap
    return !!m && m.loaded() && m.isStyleLoaded()
  })
  await page.waitForTimeout(400)
}
