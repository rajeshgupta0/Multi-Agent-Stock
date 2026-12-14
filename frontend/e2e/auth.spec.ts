import { expect, test } from '@playwright/test'
import { PASSWORD, logout, openFromSearch, register, uniqueEmail } from './helpers'

/**
 * Runs against the e2e stack (tests/e2e_server.py + Vite, started by playwright.config.ts).
 * Each test registers a fresh, unique account.
 */

test('register → workspace → logout → login → workspace', async ({ page }) => {
  const email = uniqueEmail('flow')

  await register(page, email)
  await expect(page).toHaveURL(/\/workspace$/)
  await expect(page.getByText('Search a company to start your research.')).toBeVisible()
  await expect(page.getByText('Welcome, E2E')).toBeVisible()

  // The session survives a full reload (silent refresh from the httpOnly cookie).
  await page.reload()
  await expect(page).toHaveURL(/\/workspace$/)
  await expect(page.getByText('Search a company to start your research.')).toBeVisible()

  await logout(page)

  // Logged out: the workspace is protected again.
  await page.goto('/workspace')
  await expect(page).toHaveURL(/\/login$/)

  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/workspace$/)
  await expect(page.getByText('Search a company to start your research.')).toBeVisible()
})

test('wrong password shows an error', async ({ page }) => {
  const email = uniqueEmail('wrongpw')
  await register(page, email)
  await expect(page).toHaveURL(/\/workspace$/)
  await logout(page)

  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill('not-the-password-1')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toHaveText('Incorrect email or password')
  await expect(page).toHaveURL(/\/login$/)
})

test('duplicate email shows the server error banner', async ({ page }) => {
  const email = uniqueEmail('dup')
  await register(page, email)
  await expect(page).toHaveURL(/\/workspace$/)
  await logout(page)

  await page.goto('/register')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Full name').fill('E2E Tester')
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByLabel('Confirm password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('alert')).toHaveText('An account with this email already exists')
})

test('search a company and add it to the watchlist', async ({ page }) => {
  await register(page, uniqueEmail('watch'))
  await expect(page).toHaveURL(/\/workspace$/)

  await openFromSearch(page, 'Infosys', /INFY.*NSE/)
  await expect(page).toHaveURL(/\/stock\/NSE\/INFY/)
  await page.getByRole('button', { name: 'Add INFY (NSE) to watchlist' }).click()
  await expect(page.getByRole('button', { name: 'Remove INFY (NSE) from watchlist' })).toBeVisible()

  await page
    .getByRole('navigation', { name: 'Workspace' })
    .getByRole('link', { name: 'Watchlist' })
    .click()
  const row = page.getByRole('row', { name: /INFY/ })
  await expect(row).toContainText('Infosys Limited')
  await expect(row).toContainText('INR')
  await expect(row).toContainText('Not available')
})

test('the layout works at 360px wide', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 })
  await register(page, uniqueEmail('mobile'))
  await expect(page).toHaveURL(/\/workspace$/)
  // Sidebar collapses into a menu button.
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page
    .getByRole('navigation', { name: 'Workspace' })
    .getByRole('link', { name: 'Settings' })
    .click()
  await expect(page).toHaveURL(/\/settings\/profile$/)
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  )
  expect(overflow).toBe(false)
})
