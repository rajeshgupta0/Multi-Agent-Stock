import { expect, test } from '@playwright/test'
import { register, uniqueEmail } from './helpers'

test('first-login onboarding saves preferences, which persist and can be changed', async ({
  page,
}) => {
  await register(page, uniqueEmail('prefs'), { onboarding: 'keep' })
  const dialog = page.getByRole('dialog', { name: 'Welcome to StockSage' })
  await dialog.getByLabel('NYSE', { exact: false }).check()
  await dialog.getByLabel('3Y').check()
  await dialog.getByRole('button', { name: 'Save preferences' }).click()
  await expect(dialog).toBeHidden()

  await page.goto('/settings/preferences')
  await expect(page.getByLabel('Analysis period')).toHaveValue('3Y')

  await page.getByLabel('Analysis period').selectOption('5Y')
  await expect(page.getByText(/Saved automatically/)).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('Analysis period')).toHaveValue('5Y')
  // Onboarding is not shown again.
  await expect(page.getByRole('dialog', { name: 'Welcome to StockSage' })).toHaveCount(0)
})
