import { defineConfig } from '@playwright/test'

/**
 * Browser journeys. Live provider endpoints are always mocked in the page; the backend runs
 * with the TomTom key blanked, and only its provider-free demo endpoint is used for data.
 *
 * Locally: the installed Google Chrome (no download). CI: Playwright's bundled Chromium
 * (`npx playwright install --with-deps chromium`) with software WebGL for MapLibre, and the
 * offline basemap (E2E_OFFLINE_BASEMAP=1) so no external tile service is needed.
 */
const CI = Boolean(process.env.CI)

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  expect: { timeout: CI ? 10_000 : 5_000 },
  fullyParallel: false,
  workers: 1,
  forbidOnly: CI,
  reporter: CI ? [['list'], ['html', { open: 'never', outputFolder: '../artifacts/playwright-report' }]] : [['list']],
  outputDir: '../artifacts/playwright',
  use: {
    baseURL: 'http://localhost:5173',
    channel: CI ? undefined : 'chrome',
    launchOptions: CI ? { args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] } : undefined,
    headless: true,
    viewport: { width: 1440, height: 900 },
    timezoneId: 'Asia/Bangkok', // a browser zone far from the trip's zone
    screenshot: 'only-on-failure',
    trace: CI ? 'retain-on-failure' : 'off',
  },
  webServer: [
    {
      command:
        'cd ../backend && TOMTOM_API_KEY= DJANGO_DEBUG=true uv run python manage.py runserver 127.0.0.1:8000 --noreload',
      url: 'http://127.0.0.1:8000/api/health',
      reuseExistingServer: !CI,
      timeout: 120_000,
    },
    {
      command: 'npm run dev -- --port 5173 --strictPort',
      url: 'http://localhost:5173',
      reuseExistingServer: !CI,
      timeout: 120_000,
    },
  ],
})
