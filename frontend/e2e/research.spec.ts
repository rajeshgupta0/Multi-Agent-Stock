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

  // Report: in-app preview and downloads.
  await page.getByRole('link', { name: 'Open report' }).click()
  await expect(page).toHaveURL(/\/reports\?task=/)
  const preview = page.frameLocator('iframe[title="Research report for INFY"]')
  await expect(preview.getByText('Sources & Methodology').first()).toBeVisible({
    timeout: 60_000,
  })
  await expect(
    preview.getByText('For research and educational purposes only. Not investment advice.').first(),
  ).toBeVisible()

  const md = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download Markdown report for INFY' }).click()
  expect((await md).suggestedFilename()).toMatch(/INFY.*\.md$/)

  // PDF needs WeasyPrint's native libraries (installed in CI and the Docker image). Where
  // they are missing the API answers 503 PDF_UNAVAILABLE and the UI says so instead.
  const pdfButton = page.getByRole('button', { name: 'Download PDF report for INFY' })
  if (process.env.CI || process.env.E2E_REQUIRE_PDF) {
    const pdf = page.waitForEvent('download')
    await pdfButton.click()
    const file = await pdf
    expect(file.suggestedFilename()).toMatch(/INFY.*\.pdf$/)
    expect(await file.path()).toBeTruthy()
  } else {
    await pdfButton.click()
    await expect(page.getByText(/use format=html and print instead/)).toBeVisible()
  }

  // The generated reports are listed.
  await page.goto('/reports')
  await expect(page.getByRole('main')).toContainText('INFY')
})
