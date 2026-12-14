import { expect, test } from '@playwright/test'

const DISCLAIMER = 'For research and educational purposes only. Not investment advice.'

test('landing page renders the shell', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('link', { name: /StockSage/ })).toBeVisible()
  await expect(page.getByText(DISCLAIMER)).toBeVisible()
})

test('unknown routes show the 404 page', async ({ page }) => {
  await page.goto('/definitely-not-a-page')
  await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible()
})
