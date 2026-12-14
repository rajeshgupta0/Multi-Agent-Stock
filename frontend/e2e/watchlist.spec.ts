import { expect, test } from '@playwright/test'
import { register, uniqueEmail } from './helpers'

test('add a company to the watchlist, see it on the dashboard, then remove it', async ({
  page,
}) => {
  await register(page, uniqueEmail('watchlist'))
  // New accounts search their default markets (India); open the US listing directly.
  await page.goto('/stock/NASDAQ/AAPL')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Apple')
  await page.getByRole('button', { name: 'Add AAPL (NASDAQ) to watchlist' }).click()
  await expect(
    page.getByRole('button', { name: 'Remove AAPL (NASDAQ) from watchlist' }),
  ).toBeVisible()

  await page
    .getByRole('navigation', { name: 'Workspace' })
    .getByRole('link', { name: 'Watchlist' })
    .click()
  const row = page.getByRole('row', { name: /AAPL/ })
  await expect(row).toContainText('USD')

  await page.getByRole('button', { name: 'Remove AAPL (NASDAQ) from watchlist' }).click()
  await expect(page.getByRole('row', { name: /AAPL/ })).toHaveCount(0)
  await page.reload()
  await expect(page.getByRole('row', { name: /AAPL/ })).toHaveCount(0)
})
