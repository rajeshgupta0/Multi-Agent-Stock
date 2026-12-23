import { execFileSync } from 'node:child_process'

import { expect, test } from '@playwright/test'
import { login, logout, openFromSearch, register, uniqueEmail } from './helpers'

/**
 * The 16-step workflow of the Module 10 document, for one Indian and one US company, ending with
 * a check of the PostgreSQL rows. Fixture data by default; with real providers:
 *   LIVE_TESTS=1 npx playwright test workflow
 */
test.skip(Boolean(process.env.E2E_BASE_URL), 'reads the local e2e database')

const python =
  process.env.E2E_PYTHON ??
  (process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python')

for (const c of [
  { query: 'Infosys', symbol: 'INFY', market: 'NSE', currency: 'INR' },
  { query: 'Apple', symbol: 'AAPL', market: 'NASDAQ', currency: 'USD' },
]) {
  test(`complete workflow for ${c.symbol}`, async ({ page }) => {
    test.setTimeout(300_000)
    const done = (step: string) => console.log(`${c.symbol}  ${step}`)
    const email = uniqueEmail(`flow-${c.symbol.toLowerCase()}`)
    await register(page, email)
    await logout(page)
    await login(page, email)
    done('1 logged in')

    if (c.market !== 'NSE') {
      await page.goto('/settings/preferences')
      const market = page.getByRole('checkbox', { name: /nasdaq/i })
      await market.click() // saved automatically
      await expect(market).toBeChecked()
      await page.goto('/workspace')
    }
    const searched = page.waitForResponse((r) => r.url().includes('/securities/search'))
    await openFromSearch(page, c.query, new RegExp(`${c.symbol}.*${c.market}`, 'i'))
    expect((await searched).status()).toBe(200)
    await expect(page.locator('.js-plotly-plot').first()).toBeVisible({ timeout: 60_000 })
    done('2-4 searched, FastAPI answered, validated market data shown')

    const agentCalls: string[] = []
    page.on('request', (r) => {
      if (r.method() === 'POST' && r.url().includes('/agents/')) agentCalls.push(r.url())
    })
    const started = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith('/research'),
    )
    await page
      .getByRole('button', { name: /Start full research/ })
      .first()
      .click()
    expect((await started).status()).toBe(202)
    const { task_id: taskId } = (await (await started).json()) as { task_id: string }
    done('5-6 one request started the Supervisor')

    for (const agent of ['fundamental', 'technical', 'news', 'risk']) {
      await expect(page.getByTestId(`agent-${agent}`)).toContainText('Completed', {
        timeout: 240_000,
      })
    }
    done('7-10 four agents completed and their outputs passed validation')
    await expect(page.getByTestId('report-status')).toContainText(/Completed|Partial/, {
      timeout: 120_000,
    })
    done('11 report generated')

    const rows = execFileSync(python, ['-m', 'scripts.check_stored_run', taskId, c.currency], {
      cwd: '../backend',
      encoding: 'utf-8',
      env: {
        ...process.env,
        JWT_SECRET: 'e2e-only-jwt-secret-0123456789abcdef-not-for-prod',
        DATABASE_URL:
          process.env.E2E_DATABASE_URL ??
          'postgresql+asyncpg://stocksage:stocksage@localhost:5432/stocksage_e2e',
      },
    })
    done(`12 stored in PostgreSQL\n${rows.trim()}`)

    await expect(page.getByTestId('executive-summary')).toBeVisible()
    done('13 dashboard shows the results')
    await page.goto('/research')
    const row = page.getByTestId('history-item')
    await expect(row).toContainText(c.symbol)
    done('14 history lists the run')
    await row.getByRole('link', { name: `Open report for ${c.symbol}` }).click()
    for (const [step, label, ext] of [
      ['15', 'PDF', 'pdf'],
      ['16', 'Markdown', 'md'],
    ]) {
      const download = page.waitForEvent('download')
      await page.getByRole('button', { name: `Download ${label} report for ${c.symbol}` }).click()
      const name = (await download).suggestedFilename()
      expect(name).toMatch(new RegExp(`^${c.symbol}_${c.market}_.*\\.${ext}$`))
      done(`${step} downloaded ${name}`)
    }
    expect(agentCalls).toEqual([]) // the browser never calls the agents itself
  })
}
