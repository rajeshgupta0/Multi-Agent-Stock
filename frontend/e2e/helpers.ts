import { expect, type Page } from '@playwright/test'

/** Test-only password for throwaway e2e accounts (local e2e database only). */
export const PASSWORD = 'correct-horse-42'

export function uniqueEmail(tag: string): string {
  return `e2e-${tag}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`
}

/**
 * Register a fresh account and land on the workspace. New accounts see the first-login
 * onboarding dialog; by default it is skipped so the test continues on the dashboard.
 */
export async function register(
  page: Page,
  email: string,
  {
    name = 'E2E Tester',
    onboarding = 'skip',
  }: { name?: string; onboarding?: 'skip' | 'keep' } = {},
) {
  await page.goto('/register')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Full name').fill(name)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByLabel('Confirm password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  // Registration + sign-in hash the password twice (argon2): allow for a busy machine.
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 45_000 })
  const dialog = page.getByRole('dialog', { name: 'Welcome to StockSage' })
  await expect(dialog).toBeVisible()
  if (onboarding === 'skip') {
    await dialog.getByRole('button', { name: 'Skip for now' }).click()
    await expect(dialog).toBeHidden()
  }
}

export async function login(page: Page, email: string) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 45_000 })
}

export async function logout(page: Page) {
  await page.getByRole('button', { name: /open user menu/i }).click()
  await page.getByRole('menuitem', { name: 'Log out' }).click()
  await expect(page).toHaveURL(/\/login$/)
}

/** Search from the global search box and open the first option matching `option`. */
export async function openFromSearch(page: Page, query: string, option: RegExp) {
  await page.getByRole('combobox').fill(query)
  await page.getByRole('option', { name: option }).first().click()
}
