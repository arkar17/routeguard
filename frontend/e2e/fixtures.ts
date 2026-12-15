import { expect, type Page, test as base } from '@playwright/test'

import type { PlanResponse } from '../src/types/api'

/** Synthetic live-shaped response: the demo scenario relabelled for a mocked live journey. */
export async function syntheticLivePlan(page: Page, scenario = 'mixed-risk'): Promise<PlanResponse> {
  const res = await page.request.get(`http://127.0.0.1:8000/api/demo/scenario?name=${scenario}`)
  const body = (await res.json()) as PlanResponse
  return { ...body, mode: 'live', demo: undefined, disclaimer: 'Test fixture (synthetic).' }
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
    await page.route('**/api/trips/plan', (r) => r.fulfill({ status: 599, body: 'unmocked live plan' }))
    await page.route('**/api/geocode**', (r) => r.fulfill({ status: 599, body: 'unmocked geocode' }))
    await provide(external)
    expect(external.filter((h) => /tomtom|open-meteo/.test(h))).toEqual([])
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
