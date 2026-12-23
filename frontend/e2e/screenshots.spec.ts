import { expect, test } from '@playwright/test'
import { openFromSearch, register, uniqueEmail } from './helpers'

/**
 * Captures the pictures used by README.md and docs/user-guide.md. Only runs on request:
 *   DOCS_SCREENSHOTS=1 npx playwright test screenshots
 * The data is the stored real INFY data of the e2e stack (no news sources, no LLM).
 */
test.skip(!process.env.DOCS_SCREENSHOTS, 'set DOCS_SCREENSHOTS=1 to capture')
test.use({ viewport: { width: 1280, height: 860 } })

test('capture the main screens', async ({ page }) => {
  test.setTimeout(240_000)
  const shot = async (name: string, fullPage = false) => {
    await page.waitForLoadState('networkidle')
    await page.screenshot({ path: `../docs/screenshots/${name}.png`, fullPage })
  }
  await page.goto('/')
  await shot('00-home')
  await page.goto('/login')
  await shot('01-login')
  await register(page, uniqueEmail('shots'), { name: 'Demo User' })
  await page.getByRole('combobox').fill('Infosys')
  await expect(page.getByRole('option').first()).toBeVisible()
  await shot('02-search')
  await openFromSearch(page, 'Infosys', /INFY.*NSE/)
  await expect(page.locator('.js-plotly-plot').first()).toBeVisible()
  await shot('03-stock')
  await page.getByRole('button', { name: /Add INFY .*watchlist/ }).click()
  await page
    .getByRole('button', { name: /Start full research/ })
    .first()
    .click()
  await expect(page.getByTestId('agent-technical')).toBeVisible()
  await page.screenshot({ path: '../docs/screenshots/04-progress.png' })
  await expect(page.getByTestId('executive-summary')).toBeVisible({ timeout: 120_000 })
  await shot('05-dashboard-summary')
  for (const [tab, name] of [
    ['Fundamentals', '06-dashboard-fundamentals'],
    ['Technical', '07-dashboard-technical'],
    ['News', '08-dashboard-news'],
    ['Risk', '09-dashboard-risk'],
    ['Report', '10-dashboard-report'],
  ] as const) {
    await page.getByRole('tab', { name: tab }).click()
    if (tab !== 'News' && tab !== 'Report') {
      await expect(page.locator('.js-plotly-plot').first()).toBeVisible()
    }
    await page.waitForTimeout(500) // chart drawing
    await shot(name, true)
  }
  await page.getByRole('link', { name: 'Open report' }).click()
  await expect(page.getByTestId('report-meta')).toBeVisible()
  await shot('11-report')
  await page.goto('/research')
  await expect(page.getByTestId('history-item')).toBeVisible()
  await shot('12-history')
  await page.goto('/watchlist')
  await expect(page.getByRole('button', { name: /Start full research/ })).toBeVisible()
  await shot('13-watchlist')
  await page.goto('/workspace')
  await expect(page.getByText('INFY').first()).toBeVisible()
  await shot('14-workspace')
})
