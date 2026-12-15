import { defineConfig } from '@playwright/test'

/**
 * Browser journeys. Uses the locally installed Google Chrome (no browser download).
 * Live provider endpoints are always mocked in the page; the backend runs with the
 * TomTom key blanked, and only its provider-free demo endpoint is used for data.
 */
export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  outputDir: '../artifacts/playwright',
  use: {
    baseURL: 'http://localhost:5173',
    channel: 'chrome',
    headless: true,
    viewport: { width: 1440, height: 900 },
    timezoneId: 'Asia/Bangkok', // a browser zone far from the trip's zone
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      command:
        'cd ../backend && TOMTOM_API_KEY= DJANGO_DEBUG=true uv run python manage.py runserver 127.0.0.1:8000 --noreload',
      url: 'http://127.0.0.1:8000/api/health',
      reuseExistingServer: !process.env.CI,
    },
    { command: 'npm run dev -- --port 5173 --strictPort', url: 'http://localhost:5173', reuseExistingServer: !process.env.CI },
  ],
})
