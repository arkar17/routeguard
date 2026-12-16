import { expect } from '@playwright/test'

import {
  checkpointPoint,
  mockGeocode,
  OFFLINE_BASEMAP,
  pickLocation,
  renderedRisks,
  syntheticLivePlan,
  test,
  waitForMapIdle,
} from './fixtures'

test('A+B: live planning journey with origin-zone departure and route comparison', async ({ page, external }) => {
  void external
  await mockGeocode(page)
  const plan = await syntheticLivePlan(page)
  let sent: Record<string, unknown> | null = null
  await page.route('**/api/trips/plan', async (route) => {
    sent = route.request().postDataJSON()
    await new Promise((r) => setTimeout(r, 600))
    await route.fulfill({ json: plan })
  })
  await page.goto('/')

  // Required-field validation is shown inline, not in tooltips.
  await page.getByRole('button', { name: 'Analyze routes' }).click()
  await expect(page.getByText('Search and select an origin')).toBeVisible()

  await pickLocation(page, 'Origin', 'Chicago')
  await pickLocation(page, 'Destination', 'Nashville')
  await expect(page.locator('#departure-timezone')).toHaveValue('America/Chicago')
  await expect(page.getByText('(from origin)')).toBeVisible()

  await page.getByRole('button', { name: 'Analyze routes' }).click()
  await expect(page.getByText('Analyzing truck routes and weather forecasts…')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Analyzing…' })).toBeDisabled()

  const routes = page.getByRole('list', { name: 'Routes' })
  await expect(routes).toBeVisible()
  // Browser runs in Asia/Bangkok; the departure is still interpreted in the origin zone.
  expect(sent).toMatchObject({ departure_timezone: 'America/Chicago', departure_local: expect.stringMatching(/T08:00:00$/) })

  const cardA = page.getByRole('article', { name: 'Route A' })
  const cardB = page.getByRole('article', { name: 'Route B' })
  const cardC = page.getByRole('article', { name: 'Route C' })
  await expect(cardA.getByText('Recommended', { exact: true })).toBeVisible()
  await expect(cardB.getByText('Fastest', { exact: true })).toBeVisible()
  await expect(cardA.getByText('Fastest', { exact: true })).toHaveCount(0)
  await expect(page.getByText(/fewer Severe-risk miles/)).toBeVisible()
  await expect(cardB.getByText('Severe 25 mi')).toBeVisible()
  await expect(cardC.getByText('Not eligible')).toBeVisible()
  await expect(cardC.getByText('No Travel weather conditions')).toBeVisible()
  await expect(cardC.getByText('Unknown 25 mi')).toBeVisible()
  await expect(page.getByText('Weather incomplete: some checkpoints are Unknown')).toBeVisible()

  // Selection is separate from the recommendation.
  await expect(cardA.getByRole('button', { pressed: true })).toBeVisible()
  await cardB.getByRole('button', { pressed: false }).click()
  await expect(cardB.getByRole('button', { pressed: true })).toBeVisible()
  await expect(cardB.getByText('Viewing on map')).toBeVisible()
  await expect(cardA.getByText('Recommended', { exact: true })).toBeVisible()
})

test('C+G: every risk level renders on the map, popups explain escalation and missing data, map is reused', async ({ page, external }) => {
  void external
  await page.goto('/')
  await page.getByRole('radio', { name: 'Demo scenario' }).click()
  await expect(page.getByText('Recommended route')).toBeVisible()
  await waitForMapIdle(page)
  await page.evaluate(() => ((window.__routeguardMap as unknown as { __marker: number }).__marker = 42))

  const seen = new Set<string>()
  for (const name of ['Route A', 'Route B', 'Route C']) {
    await page.getByRole('article', { name }).getByRole('button').first().click()
    await waitForMapIdle(page)
    for (const r of await renderedRisks(page)) seen.add(r)
  }
  expect([...seen].sort()).toEqual(['high', 'low', 'moderate', 'no_travel', 'severe', 'unknown'])

  // Route C is selected: open a No Travel checkpoint (cargo escalation) and an Unknown one.
  const noTravel = await checkpointPoint(page, 'route-3', 'no_travel')
  expect(noTravel).not.toBeNull()
  await page.mouse.move(noTravel!.x, noTravel!.y)
  await page.mouse.click(noTravel!.x, noTravel!.y)
  const popup = page.locator('.maplibregl-popup-content')
  await expect(popup).toContainText('No Travel risk')
  await expect(popup).toContainText('Cargo rule: Wind 48.0 mph with cargo over 30,000 lb: No Travel')
  await expect(popup).toContainText('Simulated weather — demonstration only')
  await expect(popup).toContainText('info only')
  // Close it first: on the shorter map (timeline below) it can cover the next checkpoint.
  await page.locator('.maplibregl-popup-close-button').click()
  await expect(popup).toHaveCount(0)

  const unknown = await checkpointPoint(page, 'route-3', 'unknown')
  await page.mouse.move(unknown!.x, unknown!.y)
  await page.mouse.click(unknown!.x, unknown!.y)
  await expect(popup).toContainText('Unknown risk')
  await expect(popup).toContainText('Rainfall')
  await expect(popup).toContainText('Unavailable')
  await expect(popup).toContainText('Missing: rain')

  await page.getByRole('button', { name: /Checkpoint risk/ }).click()
  await page.getByRole('button', { name: 'Fit routes' }).click()
  expect(await page.evaluate(() => (window.__routeguardMap as unknown as { __marker?: number }).__marker)).toBe(42)
  // The offline CI basemap has no OSM data, so there is nothing to attribute there.
  if (!OFFLINE_BASEMAP) await expect(page.locator('.maplibregl-ctrl-attrib-inner')).toContainText('OpenStreetMap')
})

test('D: no eligible route and provider failure states', async ({ page, external }) => {
  void external
  await page.goto('/')
  await page.getByRole('radio', { name: 'Demo scenario' }).click()
  await page.getByLabel('Demonstration scenario').selectOption('no-eligible-route')
  await expect(page.getByText('No recommended route')).toBeVisible()
  await expect(page.getByText(/No route can be recommended: No Travel weather conditions/)).toBeVisible()
  await expect(page.getByRole('article')).toHaveCount(3) // all routes stay visible

  await page.getByRole('button', { name: 'Return to live planning' }).click()
  await mockGeocode(page)
  await page.route('**/api/trips/plan', (r) =>
    r.fulfill({ status: 503, json: { code: 'provider_unavailable', message: 'The routing provider is unavailable.' } }),
  )
  await pickLocation(page, 'Origin', 'Chicago')
  await pickLocation(page, 'Destination', 'Nashville')
  await page.getByRole('button', { name: 'Analyze routes' }).click()
  const alert = page.getByRole('alert').filter({ hasText: 'Routing provider unavailable' })
  await expect(alert).toBeVisible()
  await expect(alert.getByRole('button', { name: 'Try again' })).toBeVisible()
  await expect(page.getByText(/stack|Traceback|api\.tomtom\.com/)).toHaveCount(0)
})

test('E: demo mode is labelled, provider-free and can be left', async ({ page, external }) => {
  const api: string[] = []
  page.on('request', (r) => r.url().includes('/api/') && api.push(new URL(r.url()).pathname))
  await page.goto('/')
  await page.getByRole('radio', { name: 'Demo scenario' }).click()
  await expect(page.getByRole('region', { name: 'Demonstration mode' })).toContainText('Simulated Data — Demonstration Only')
  await expect(page.getByText('Simulated Data — Demonstration Only').nth(1)).toBeVisible() // map strip
  await expect(page.getByText('Simulated weather (demonstration only, not a forecast)')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Analyze routes' })).toBeHidden()
  expect(api.filter((p) => p.includes('/trips/plan') || p.includes('/geocode'))).toEqual([])
  expect(external.filter((h) => /tomtom|open-meteo|weatherapi/.test(h))).toEqual([])

  await page.getByRole('button', { name: 'Return to live planning' }).click()
  await expect(page.getByRole('region', { name: 'Demonstration mode' })).toHaveCount(0)
  await expect(page.getByRole('radio', { name: 'Live planning' })).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByText('No trip analysed yet')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Analyze routes' })).toBeVisible()
})

for (const [w, h] of [[1440, 900], [390, 844]] as const) {
  test(`F: layout at ${w}x${h} has no horizontal overflow and keeps the map usable`, async ({ page, external }) => {
    void external
    await page.setViewportSize({ width: w, height: h })
    await page.goto('/')
    await page.getByRole('radio', { name: 'Demo scenario' }).click()
    await expect(page.getByText('Recommended route')).toBeVisible()
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow).toBe(0)
    // Wait for both regions (the map chunk loads lazily), then read both boxes in one
    // evaluation, in page coordinates: on phones the app
    // smooth-scrolls to the results, and two separate boundingBox() calls could straddle it.
    await expect(page.getByRole('region', { name: 'Route map' })).toBeVisible()
    await expect(page.getByRole('region', { name: 'Route comparison' })).toBeVisible()
    const { map, results } = await page.evaluate(() => {
      const box = (el: Element | null) => {
        if (!el) return null
        const r = el.getBoundingClientRect()
        return { x: r.x + window.scrollX, y: r.y + window.scrollY, width: r.width, height: r.height }
      }
      return {
        map: box(document.querySelector('[aria-label="Route map"]')),
        results: box(document.getElementById('route-comparison')),
      }
    })
    expect(map!.height).toBeGreaterThan(300)
    if (w >= 1280) expect(results!.x).toBeGreaterThan(map!.x + map!.width - 1) // side column
    else expect(results!.y).toBeGreaterThan(map!.y + map!.height - 1) // stacked below
  })
}

test('G7: hosted demo with live providers off explains it, blocks the form and opens the demo', async ({ page, external }) => {
  const liveCalls: string[] = []
  page.on('request', (r) => {
    if (/\/api\/(geocode|trips\/plan|weather\/corridor)/.test(r.url())) liveCalls.push(r.url())
  })
  await page.route('**/api/capabilities', (r) => r.fulfill({ json: { live_planning: false } }))
  await page.goto('/')
  const notice = page.getByTestId('live-unavailable')
  await expect(notice).toContainText('Live planning is turned off on this hosted demo')
  await expect(page.getByLabel('Origin', { exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Analyze routes' })).toBeDisabled()
  await notice.getByRole('button', { name: 'Open Demo scenario' }).click()
  await expect(page.getByText('Simulated Data — Demonstration Only').first()).toBeVisible()
  await expect(page.getByText('Recommended route', { exact: false }).first()).toBeVisible()
  expect(liveCalls).toEqual([])
  expect(external).toEqual([])
})
