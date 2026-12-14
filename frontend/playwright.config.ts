import { defineConfig, devices } from '@playwright/test'

/**
 * End-to-end tests run against a dedicated stack started here:
 *  - API: `python -m tests.e2e_server` (backend/) on :8100, with its own freshly migrated
 *    database and the real INFY/AAPL fixtures as market data (no network);
 *  - web app: a production build (dist-e2e/) served by `vite preview` on :5180, pointed at
 *    that API (the dev server's on-demand dependency optimisation can reload pages mid-test).
 * Set E2E_BASE_URL to test an already running deployment instead (no servers started).
 */
const external = process.env.E2E_BASE_URL
const apiPort = process.env.E2E_API_PORT ?? '8100'
const webPort = process.env.E2E_WEB_PORT ?? '5180'
// 127.0.0.1, not localhost: on Windows "localhost" tries ::1 first and each refused IPv6
// connection costs seconds before the IPv4 fallback.
const baseURL = external ?? `http://127.0.0.1:${webPort}`
const python =
  process.env.E2E_PYTHON ??
  (process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python')

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  // Every worker drives a Chromium; with more, the browsers starve the single API process of
  // CPU (argon2 password hashing slowed from 0.1 s to 10+ s with 6 workers on a laptop).
  workers: process.env.CI ? 2 : 3,
  reporter: process.env.CI
    ? [['github'], ['html', { open: 'never', outputFolder: 'playwright-report' }]]
    : 'list',
  // Several workers share one API process, so allow for queueing under parallel load.
  timeout: 60_000,
  expect: { timeout: 15_000 },
  use: { baseURL, trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: external
    ? undefined
    : [
        {
          command: `${python} -m tests.e2e_server`,
          cwd: '../backend',
          url: `http://127.0.0.1:${apiPort}/api/v1/health`,
          env: { E2E_API_PORT: apiPort, E2E_FRONTEND_ORIGIN: `http://127.0.0.1:${webPort}` },
          reuseExistingServer: !process.env.CI,
          timeout: 120_000,
        },
        {
          command: `npx vite build --outDir dist-e2e --emptyOutDir && npx vite preview --outDir dist-e2e --host 127.0.0.1 --port ${webPort} --strictPort`,
          url: baseURL,
          // Same site as the web app (127.0.0.1), so the SameSite=Lax refresh cookie is sent.
          env: { VITE_API_URL: `http://127.0.0.1:${apiPort}/api/v1` },
          reuseExistingServer: !process.env.CI,
          timeout: 180_000,
        },
      ],
})
