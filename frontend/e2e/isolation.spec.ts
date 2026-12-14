import { expect, test } from '@playwright/test'
import { openFromSearch, register, uniqueEmail } from './helpers'

test("one user cannot see another user's research, watchlist or reports", async ({ browser }) => {
  test.setTimeout(180_000)
  const alice = await browser.newContext()
  const bob = await browser.newContext()
  const a = await alice.newPage()
  const b = await bob.newPage()

  await register(a, uniqueEmail('iso-a'))
  await openFromSearch(a, 'Infosys', /INFY.*NSE/)
  await a.getByRole('button', { name: 'Add INFY (NSE) to watchlist' }).click()
  await a
    .getByRole('button', { name: /Start full research/ })
    .first()
    .click()
  await expect(a).toHaveURL(/\/research\/[0-9a-f-]{36}$/)
  const taskUrl = new URL(a.url()).pathname
  await expect(a.getByText(/^(Completed|Partial)$/).first()).toBeVisible({ timeout: 120_000 })

  await register(b, uniqueEmail('iso-b'))
  await b.goto(taskUrl)
  await expect(b.getByText('This research task was not found.')).toBeVisible()
  await b.goto('/research')
  await expect(b.getByText('INFY')).toHaveCount(0)
  await b.goto('/watchlist')
  await expect(b.getByRole('row', { name: /INFY/ })).toHaveCount(0)
  await b.goto('/reports')
  await expect(b.getByText('INFY')).toHaveCount(0)

  // Alice still sees her own task.
  await a.goto('/research')
  await expect(a.getByText('INFY').first()).toBeVisible()
  await alice.close()
  await bob.close()
})
