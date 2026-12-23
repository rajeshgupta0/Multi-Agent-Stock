import { screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import { useServiceStore } from '@/store/service'
import { apiError, json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

beforeEach(() => {
  resetStores()
  useServiceStore.setState({ problem: null })
})
const signedIn = { 'POST /auth/refresh': json(tokens()) }

it('shows a banner while the database is down and removes it after recovery', async () => {
  let up = false
  mockFetch({
    ...signedIn,
    'GET /watchlist': () => apiError(503, 'DATABASE_UNAVAILABLE', 'The database is down.'),
    'GET /health': () =>
      json({ status: up ? 'ok' : 'degraded', db: up ? 'ok' : 'down', version: '1' }),
  })
  renderRoute('/watchlist')
  expect(await screen.findByText(/cannot reach its database right now/)).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Watchlist' })).toBeInTheDocument() // no blank page
  up = true
  await waitFor(() => expect(screen.queryByText(/cannot reach its database/)).toBeNull(), {
    timeout: 7000,
  })
}, 10_000)

it('says so when the server cannot be reached', async () => {
  mockFetch({
    ...signedIn,
    'GET /watchlist': () => Promise.reject(new TypeError('Failed to fetch')),
    'GET /health': () => Promise.reject(new TypeError('Failed to fetch')),
  })
  renderRoute('/watchlist')
  expect(await screen.findByText(/server cannot be reached/)).toBeInTheDocument()
})

it('shows the provider message when the data provider is busy', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  mockFetch({
    ...signedIn,
    'GET /reports': () => apiError(503, 'PROVIDER_BUSY', 'The data provider is busy.'),
  })
  renderRoute('/reports')
  expect(await screen.findByText('The data provider is busy.', {}, { timeout: 8000 })).toBeVisible()
}, 10_000)

const METRICS = {
  generated_at: '2026-12-23T10:00:00Z',
  tasks_by_status: { completed: 4, partial: 1 },
  agent_completion: { part: 19, total: 20, value: 0.95 },
  agents: [
    {
      agent: 'news',
      completion: { part: 4, total: 5, value: 0.8 },
      timing: { count: 5, median_seconds: 3.2, p90_seconds: 9.1 },
    },
  ],
  task_timing: { count: 5, median_seconds: 12.5, p90_seconds: 30 },
  citation_coverage: 1,
  report_completeness: 0.857,
  reports: 5,
  links_open: { part: 0, total: 0, value: null },
  links_blocked: 2,
  links_unchecked: 9,
  cost: {
    tasks: 5,
    input_tokens: 0,
    output_tokens: 0,
    tokens_per_task: 0,
    cost_usd_per_task: 0,
    note: 'No LLM tokens were used.',
  },
  max_tasks: 500,
}

it('shows admins the evaluation metrics', async () => {
  mockFetch({ ...signedIn, 'GET /admin/metrics': json(METRICS) })
  renderRoute('/admin/metrics')
  expect(await screen.findByText('95.0% (19/20)')).toBeInTheDocument()
  expect(screen.getByRole('row', { name: /news 80\.0% \(4\/5\) 3\.20 s \/ 9\.10 s/ })).toBeVisible()
  expect(screen.getByText('Not measured')).toBeInTheDocument()
})

it('hides the metrics page from everyone else', async () => {
  mockFetch({ ...signedIn, 'GET /admin/metrics': () => apiError(404, 'NOT_FOUND', 'Not found') })
  renderRoute('/admin/metrics')
  expect(await screen.findByRole('heading', { name: /not found/i })).toBeInTheDocument()
})
