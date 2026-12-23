import { statSync } from 'node:fs'

import { expect, test } from '@playwright/test'
import { openFromSearch, register, uniqueEmail } from './helpers'

/**
 * Full research run on the e2e stack (fixture market data, no news sources, no LLM):
 * search → stock page → Start full research → live progress → results → report → download.
 */
test('run full research, follow progress, open the report and download it', async ({ page }) => {
  test.setTimeout(180_000)
  await register(page, uniqueEmail('research'))
  await openFromSearch(page, 'Infosys', /INFY.*NSE/)
  await expect(page).toHaveURL(/\/stock\/NSE\/INFY/)

  await page
    .getByRole('button', { name: /Start full research/ })
    .first()
    .click()
  await expect(page).toHaveURL(/\/research\/[0-9a-f-]{36}$/)

  // Live status: one row per agent, each ending in Completed.
  for (const name of ['fundamental', 'technical', 'news', 'risk']) {
    await expect(page.getByTestId(`agent-${name}`)).toContainText('Completed', {
      timeout: 120_000,
    })
  }

  // Results replace the waiting state (completed, or partial when an agent has gaps).
  await expect(page.getByTestId('executive-summary')).toBeVisible({ timeout: 120_000 })
  await expect(page.getByText(/^(Completed|Partial)$/).first()).toBeVisible()
  await expect(page.getByTestId('coverage')).toContainText('Technical')

  // Conflicts and warnings have their own place, also when there is nothing to report.
  const conflicts = page
    .locator('section')
    .filter({ has: page.getByRole('heading', { name: 'Conflicting signals' }) })
  await expect(conflicts).toContainText(/Why it needs attention|No conflicts were detected/)

  // Every section of the run is on this page, in tabs.
  const metrics = page.getByRole('tab', { name: 'Fundamentals' })
  await metrics.click()
  await expect(page.getByTestId('key-figures')).toContainText('P/E')
  await page.getByRole('tab', { name: 'Technical' }).click()
  await expect(page.getByRole('heading', { name: 'Indicator charts' })).toBeVisible()
  await page.getByRole('tab', { name: 'Risk' }).click()
  await expect(page.getByRole('heading', { name: 'Overall risk level' })).toBeVisible()

  // The report: seven sections, citations, downloads.
  await expect(page.getByTestId('report-status')).toContainText(/Completed|Partial/)
  await page.getByRole('link', { name: 'Open report' }).click()
  await expect(page).toHaveURL(/\/reports\/[0-9a-f-]{36}$/)
  await expect(page.getByTestId('report-meta')).toBeInViewport() // opens at the top
  for (const title of [
    'A. Company Overview',
    'B. Fundamental Analysis',
    'C. Technical Analysis',
    'D. News and Sentiment',
    'E. Risk Assessment',
    'F. Conflicting Findings',
    'G. Sources and Limitations',
  ]) {
    await expect(page.getByRole('heading', { name: title })).toBeVisible()
  }
  await page.getByRole('link', { name: 'Source 1', exact: true }).first().click()
  await expect(page.locator('#source-1')).toBeInViewport()

  for (const [label, ext] of [
    ['PDF', 'pdf'],
    ['Markdown', 'md'],
  ] as const) {
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: `Download ${label} report for INFY` }).click()
    const file = await download
    expect(file.suggestedFilename()).toMatch(
      new RegExp(`^INFY_NSE_\\d{4}-\\d{2}-\\d{2}_report\\.${ext}$`),
    )
    expect(statSync(await file.path()).size).toBeGreaterThan(5_000)
  }

  // Saved stocks, then the history shows the task with its report.
  await page.goto('/stock/NSE/INFY')
  await page.getByRole('button', { name: /Add INFY .*watchlist/ }).click()
  await page.goto('/watchlist')
  await expect(page.getByRole('button', { name: 'Start full research for INFY' })).toBeVisible()
  await page.goto('/research')
  const row = page.getByTestId('history-item')
  await expect(row).toContainText('Infosys')
  await expect(row.getByRole('link', { name: 'Open report for INFY' })).toBeVisible()
  await page.goto('/reports')
  await expect(page.getByTestId('report-item')).toContainText('INFY')
})
