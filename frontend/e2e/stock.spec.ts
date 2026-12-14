import { expect, test } from '@playwright/test'
import { register, uniqueEmail } from './helpers'

/**
 * Runs against the e2e stack: market data is the real, labelled INFY/AAPL fixtures served by
 * tests/e2e_server.py (no network).
 */
test('search "Infosys" → choose NSE → overview renders chart and provenance', async ({ page }) => {
  await register(page, uniqueEmail('stock'))

  const search = page.getByRole('combobox')
  await search.fill('Infosys')
  const nse = page.getByRole('option', { name: /INFY.*Infosys Limited.*NSE.*INR/ })
  await expect(nse).toBeVisible()
  // Keyboard: move to the NSE row and open it.
  const options = page.getByRole('option')
  const count = await options.count()
  let index = 0
  for (let i = 0; i < count; i++) {
    if (/NSE/.test((await options.nth(i).textContent()) ?? '')) {
      index = i
      break
    }
  }
  for (let i = 0; i <= index; i++) await search.press('ArrowDown')
  await search.press('Enter')

  await expect(page).toHaveURL(/\/stock\/NSE\/INFY/)
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Infosys')
  await expect(page.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true')

  const chart = page.getByTestId('price-chart')
  await expect(chart.locator('.js-plotly-plot')).toBeVisible({ timeout: 45_000 })
  await expect(chart.locator('.main-svg').first()).toBeVisible()
  // The chart must take up real space in its card (a zero-height container once let it
  // spill over the tables below).
  const box = await chart.boundingBox()
  expect(box?.height ?? 0).toBeGreaterThan(300)

  const provenance = page.getByTestId('provenance').first()
  await expect(provenance).toContainText('Source: yfinance')
  await expect(provenance).toContainText('Retrieved:')
  await expect(provenance).toContainText('Last trading day:')

  await expect(page.getByRole('region', { name: 'Data quality' })).toContainText('Quality score')
  await expect(
    page.getByRole('region', { name: 'Daily prices (OHLCV)' }).getByRole('row').nth(1),
  ).toBeVisible()
})

test('technical tab runs the analysis and draws the linked charts', async ({ page }) => {
  await register(page, uniqueEmail('tech'))

  await page.goto('/stock/NSE/INFY?tab=technical')
  await expect(page.getByRole('tab', { name: 'Technical' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  // Auto-runs on open.
  const rsi = page.getByTestId('indicator-rsi_14')
  await expect(rsi).toContainText('RSI', { timeout: 60_000 })
  await expect(rsi).toContainText(/Overbought zone|Oversold zone|Between 30 and 70/)
  const chart = page.getByRole('figure', { name: /Technical indicator charts/ })
  await expect(chart.locator('.js-plotly-plot')).toBeVisible()
  expect((await chart.boundingBox())?.height ?? 0).toBeGreaterThan(600)
  await expect(page.getByTestId('technical-explanation')).toContainText('not predictions')

  await page.getByRole('button', { name: 'Methodology' }).click()
  await expect(page.getByRole('dialog', { name: 'Methodology' })).toContainText('Wilder')
  await page.keyboard.press('Escape')

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download indicator CSV' }).click()
  expect((await download).suggestedFilename()).toMatch(/INFY-.*-indicators\.csv/)
})
