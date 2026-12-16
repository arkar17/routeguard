import { expect, type Page, type Request } from '@playwright/test'

import type { CorridorResponse } from '../src/types/api'
import { cellColor, cellValue, type CorridorLayer } from '../src/utils/corridorStyle'
import { formatFrameTime } from '../src/utils/format'
import {
  checkpointPoint,
  corridorColors,
  mockGeocode,
  pickLocation,
  renderedRisks,
  syntheticLiveCorridor,
  syntheticLivePlan,
  test,
  waitForMapIdle,
} from './fixtures'

function expectedColors(corridor: CorridorResponse, layer: CorridorLayer, hour: number) {
  return corridor.cells.map((c) => cellColor(layer, cellValue(c, layer, hour)))
}

async function analyze(page: Page) {
  await pickLocation(page, 'Origin', 'Chicago')
  await pickLocation(page, 'Destination', 'Nashville')
  await page.getByRole('button', { name: 'Analyze routes' }).click()
}

async function expectColors(page: Page, corridor: CorridorResponse, layer: CorridorLayer, hour: number) {
  const want = expectedColors(corridor, layer, hour)
  await expect.poll(() => corridorColors(page)).toEqual(want)
}

test('G5-1: corridor loads after analysis; slider and layers change only the heatmap', async ({ page, external }) => {
  const plan = await syntheticLivePlan(page)
  const corridor = await syntheticLiveCorridor(page)
  const calls: Request[] = []
  await mockGeocode(page)
  await page.route('**/api/trips/plan', (r) => r.fulfill({ json: plan }))
  await page.route('**/api/weather/corridor', async (r) => {
    calls.push(r.request())
    await r.fulfill({ json: corridor })
  })
  const apiRequests: string[] = []
  page.on('request', (r) => {
    const path = new URL(r.url()).pathname
    if (/\/api\/(trips|weather|demo)/.test(path)) apiRequests.push(path)
  })

  await page.goto('/')
  await expect(page.getByText('Analyze routes to load the 0–48 h corridor forecast.')).toBeVisible()
  await analyze(page)
  await expect(page.getByText('Recommended route', { exact: true })).toBeVisible()
  const slider = page.getByLabel(/Forecast hour/)
  await expect(slider).toHaveValue('0')
  expect(calls).toHaveLength(1)

  // Request: stateless geometry from the plan, bounded, original cargo; no new routing call.
  const body = calls[0]!.postDataJSON() as { routes: { coordinates: number[][] }[]; load_weight_lb: number }
  expect(body.routes).toHaveLength(plan.routes.length)
  expect(body.load_weight_lb).toBe(plan.load_weight_lb)
  for (const r of body.routes) expect(r.coordinates.length).toBeLessThanOrEqual(2000)

  await waitForMapIdle(page)
  const map = await page.evaluateHandle(() => window.__routeguardMap)
  const recommendation = await page.locator('#route-comparison').innerText()
  const risksBefore = (await renderedRisks(page)).sort()

  // Hour 0 and 48: timestamps in the origin zone (browser runs in Asia/Bangkok).
  const zone = plan.departure_timezone
  await expect(page.getByTestId('frame-time')).toHaveText(formatFrameTime(corridor.frame_times[0]!, zone))
  await expectColors(page, corridor, 'risk', 0)
  await slider.fill('48')
  await expect(page.getByText('Forecast hour +48 h')).toBeVisible()
  await expect(page.getByTestId('frame-time')).toHaveText(formatFrameTime(corridor.frame_times[48]!, zone))
  await expectColors(page, corridor, 'risk', 48)
  await slider.fill('30')
  await expectColors(page, corridor, 'risk', 30)

  // Keyboard: native range input.
  await slider.focus()
  await page.keyboard.press('ArrowRight')
  await expect(slider).toHaveValue('31')

  for (const [name, layer] of [
    ['Sustained wind', 'wind'],
    ['Rainfall', 'rain'],
    ['Snowfall', 'snow'],
    ['Combined weather risk', 'risk'],
  ] as const) {
    await page.getByRole('radio', { name }).check({ force: true })
    await expectColors(page, corridor, layer, 31)
    await expect(page.getByRole('group', { name: `${name} legend` })).toBeVisible()
  }
  // Unknown cells are distinguishable (dashed outline layer + Unknown legend entry).
  await expect(page.getByRole('group', { name: 'Combined weather risk legend' })).toContainText('Unknown (no data)')

  // Checkpoint popups (ETA risk) still open above the heatmap and are labelled differently.
  const cp = await checkpointPoint(page, 'route-1', 'moderate')
  await page.mouse.click(cp!.x, cp!.y)
  const popup = page.locator('.maplibregl-popup-content')
  await expect(popup).toContainText('Checkpoint #')
  await expect(popup).toContainText('Moderate risk')
  await expect(popup).not.toContainText('Corridor forecast cell')
  await page.locator('.maplibregl-popup-close-button').click()

  // Visibility and opacity.
  await page.getByLabel('Weather layer opacity').fill('0.8')
  expect(await page.evaluate(() => window.__routeguardMap!.getPaintProperty('corridor-fill', 'fill-opacity'))).toBe(0.8)
  await page.getByLabel('Show weather layer').uncheck()
  expect(await page.evaluate(() => window.__routeguardMap!.getLayoutProperty('corridor-fill', 'visibility'))).toBe('none')
  await page.getByLabel('Show weather layer').check()

  // Route selection does not refetch; recommendation and ETA risks unchanged.
  await page.getByRole('article', { name: 'Route B' }).getByRole('button', { name: /Route B/ }).first().click()
  await page.getByRole('article', { name: 'Route A' }).getByRole('button', { name: /Route A/ }).first().click()
  await slider.fill('12')
  expect(await page.locator('#route-comparison').innerText()).toBe(recommendation)
  // Map rendering is asynchronous after the route clicks: poll the same assertion.
  await expect.poll(async () => (await renderedRisks(page)).sort()).toEqual(risksBefore)
  expect(apiRequests).toEqual(['/api/trips/plan', '/api/weather/corridor'])
  expect(calls).toHaveLength(1)
  expect(await page.evaluate((m) => m === window.__routeguardMap, map)).toBe(true)
  expect(external).toEqual([])
})

test('G5-2: a late corridor response from a previous trip never overwrites the new trip', async ({ page, external }) => {
  const plan1 = await syntheticLivePlan(page)
  const plan2 = await syntheticLivePlan(page)
  expect(plan1.trip_id).not.toBe(plan2.trip_id)
  const old = await syntheticLiveCorridor(page, 'OLD trip corridor')
  const fresh = await syntheticLiveCorridor(page, 'NEW trip corridor')
  let plans = 0
  let release!: () => void
  const released = new Promise<void>((res) => (release = res))
  await mockGeocode(page)
  await page.route('**/api/trips/plan', (r) => r.fulfill({ json: ++plans === 1 ? plan1 : plan2 }))
  let corridorCalls = 0
  await page.route('**/api/weather/corridor', async (r) => {
    if (++corridorCalls === 1) {
      await released
      await r.fulfill({ json: old }).catch(() => undefined) // request may already be aborted
    } else {
      await r.fulfill({ json: fresh })
    }
  })

  await page.goto('/')
  await analyze(page)
  await expect(page.getByText('Loading corridor forecast…')).toBeVisible()
  await page.getByRole('button', { name: 'Analyze routes' }).click()
  await expect(page.getByText(/NEW trip corridor/)).toBeVisible()
  release()
  await page.waitForTimeout(800)
  await expect(page.getByText(/OLD trip corridor/)).toHaveCount(0)
  await expect(page.getByText(/NEW trip corridor/)).toBeVisible()
  expect(external).toEqual([])
})

test('G5-3: corridor failure keeps the route results and offers a retry', async ({ page, external }) => {
  const plan = await syntheticLivePlan(page)
  const corridor = await syntheticLiveCorridor(page)
  let fail = true
  await mockGeocode(page)
  await page.route('**/api/trips/plan', (r) => r.fulfill({ json: plan }))
  await page.route('**/api/weather/corridor', (r) =>
    fail
      ? r.fulfill({
          status: 503,
          json: { code: 'weather_unavailable', message: 'Corridor weather is temporarily unavailable. Route results are unaffected.' },
        })
      : r.fulfill({ json: corridor }),
  )
  await page.goto('/')
  await analyze(page)
  const alert = page.getByRole('alert').filter({ hasText: 'Corridor weather is unavailable' })
  await expect(alert).toBeVisible()
  await expect(alert).not.toContainText(/open-meteo|weatherapi|Traceback|http/i)
  await expect(page.getByText('Recommended route', { exact: true })).toBeVisible()
  await expect(page.getByRole('article')).toHaveCount(3)
  fail = false
  await page.getByRole('button', { name: 'Retry corridor forecast' }).click()
  await expect(page.getByTestId('frame-time')).toBeVisible()
  expect(external).toEqual([])
})

test('G5-4: demo timeline is simulated, provider-free, and switching modes clears it', async ({ page, external }) => {
  const plan = await syntheticLivePlan(page)
  await mockGeocode(page)
  await page.route('**/api/trips/plan', (r) => r.fulfill({ json: plan }))
  // Live corridor deliberately never answers: the live view must not show demo weather.
  await page.route('**/api/weather/corridor', () => undefined)

  await page.goto('/')
  await page.getByRole('radio', { name: /Demo/ }).click()
  await expect(page.getByTestId('frame-time')).toBeVisible()
  await expect(page.getByText('Simulated weather, demonstration only.')).toBeVisible()
  const demo = { ...(await syntheticLiveCorridor(page)), mode: 'demo' as const }
  await waitForMapIdle(page)
  const before = await page.locator('#route-comparison').innerText()
  for (const h of ['18', '30', '42']) {
    await page.getByLabel(/Forecast hour/).fill(h)
    await expectColors(page, demo, 'risk', Number(h))
  }
  expect(await page.locator('#route-comparison').innerText()).toBe(before)
  // Every risk level, including Unknown, appears somewhere on the demo timeline.
  expect(new Set(demo.cells.flatMap((c) => c.risk))).toEqual(new Set([0, 1, 2, 3, 4, null]))

  await page.getByRole('button', { name: 'Return to live planning' }).click()
  await expect(page.getByText('Analyze routes to load the 0–48 h corridor forecast.')).toBeVisible()
  await expect.poll(() => page.evaluate(() => window.__routeguardMap!.querySourceFeatures('corridor').length)).toBe(0)
  await analyze(page)
  await expect(page.getByText('Loading corridor forecast…')).toBeVisible()
  await expect(page.getByText('Simulated weather, demonstration only.')).toHaveCount(0)
  expect(await page.evaluate(() => window.__routeguardMap!.querySourceFeatures('corridor').length)).toBe(0)
  expect(external).toEqual([])
})

test('G5-5: phone timeline is usable without horizontal overflow', async ({ page, external }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByRole('radio', { name: /Demo/ }).click()
  const slider = page.getByLabel(/Forecast hour/)
  await slider.scrollIntoViewIfNeeded()
  await expect(slider).toBeVisible()
  const box = (await slider.boundingBox())!
  expect(box.width).toBeGreaterThan(250)
  expect(box.x + box.width).toBeLessThanOrEqual(390)
  await slider.focus()
  await page.keyboard.press('End')
  await expect(page.getByText('Forecast hour +48 h')).toBeVisible()
  await page.getByRole('radio', { name: 'Rainfall' }).check({ force: true })
  await expect(page.getByRole('group', { name: 'Rainfall legend' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
  expect(external).toEqual([])
})

test('G6: raw route geometry over 5,000 points is thinned before the corridor request', async ({ page, external }) => {
  const plan = await syntheticLivePlan(page)
  // Densify each route to 7,000 points (as TomTom returns for Chicago–Nashville).
  for (const route of plan.routes) {
    const src = route.geometry.coordinates
    const dense: [number, number][] = []
    for (let i = 0; i < 7_000; i++) {
      const t = (i / 6_999) * (src.length - 1)
      const a = src[Math.floor(t)]!
      const b = src[Math.min(Math.floor(t) + 1, src.length - 1)]!
      const f = t - Math.floor(t)
      dense.push([a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f])
    }
    dense[6_999] = src[src.length - 1]!
    route.geometry = { type: 'LineString', coordinates: dense }
  }
  const corridor = await syntheticLiveCorridor(page)
  let body: { routes: { coordinates: [number, number][] }[] } | null = null
  await mockGeocode(page)
  await page.route('**/api/trips/plan', (r) => r.fulfill({ json: plan }))
  await page.route('**/api/weather/corridor', async (r) => {
    body = r.request().postDataJSON()
    await r.fulfill({ json: corridor })
  })
  await page.goto('/')
  await analyze(page)
  await expect(page.getByTestId('frame-time')).toBeVisible()
  expect(body).not.toBeNull()
  body!.routes.forEach((r, i) => {
    const raw = plan.routes[i]!.geometry.coordinates
    expect(r.coordinates.length).toBeLessThanOrEqual(2_000)
    expect(r.coordinates[0]).toEqual(raw[0])
    expect(r.coordinates.at(-1)).toEqual(raw.at(-1))
  })
  // The map still draws the full authoritative geometry. Rendering is asynchronous, so
  // poll the same condition instead of sampling once (a single read raced in CI).
  await expect
    .poll(() => page.evaluate(() => window.__routeguardMap!.querySourceFeatures('routes').length))
    .toBeGreaterThan(0)
  expect(external).toEqual([])
})
