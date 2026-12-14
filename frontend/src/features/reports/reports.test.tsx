import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, vi } from 'vitest'

import { apiError, json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

beforeEach(() => resetStores())

const SECURITY = {
  security_id: 's-1',
  symbol: 'INFY',
  exchange: 'NSE' as const,
  name: 'Infosys Limited',
  currency: 'INR',
}

const signedIn = {
  'POST /auth/refresh': json(tokens()),
  'GET /preferences': json({
    preferred_markets: ['NSE'],
    default_exchange: null,
    analysis_period: '1Y',
    price_interval: '1d',
    theme: null,
    updated_at: '2026-12-01T00:00:00Z',
  }),
  'GET /watchlist': json({ items: [] }),
}

const html = () =>
  new Response('<!DOCTYPE html><html><body><h2>Executive Summary</h2></body></html>', {
    headers: { 'Content-Type': 'text/html' },
  })

function report(format: string, created_at = '2026-12-02T10:00:00Z') {
  return {
    id: `r-${format}`,
    task_id: 't-1',
    format,
    size: 1000,
    created_at,
    analysis_period: '1Y',
    task_status: 'completed',
    security: SECURITY,
  }
}

const task = {
  task_id: 't-1',
  status: 'completed',
  analysis_period: '1Y',
  requested_agents: ['fundamental'],
  started_at: null,
  completed_at: '2026-12-02T09:00:00Z',
  error: null,
  created_at: '2026-12-02T08:59:00Z',
  security: SECURITY,
}

test('reports page lists reports grouped by task with downloads and preview', async () => {
  const { calls } = mockFetch({
    ...signedIn,
    'GET /reports': json({ items: [report('html'), report('md', '2026-12-02T09:00:00Z')] }),
    'GET /research/t-1': json(task),
    'GET /research/t-1/report': html(),
  })
  const createObjectURL = vi.fn(() => 'blob:report')
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() }))
  renderRoute('/reports')

  const item = await screen.findByTestId('report-item')
  expect(within(item).getByText(/Infosys Limited/)).toBeInTheDocument()
  expect(within(item).getByText(/formats: html, md/)).toBeInTheDocument()
  expect(screen.getAllByTestId('report-item')).toHaveLength(1)

  await userEvent.click(within(item).getByRole('button', { name: 'Download PDF report for INFY' }))
  await waitFor(() => expect(createObjectURL).toHaveBeenCalled())
  const download = calls.find((c) => c.path === '/research/t-1/report')
  expect(download).toBeDefined()

  await userEvent.click(within(item).getByRole('button', { name: 'Preview report for INFY' }))
  const frame = await screen.findByTitle('Research report for INFY')
  expect(frame.getAttribute('srcdoc')).toContain('Executive Summary')
  expect(frame.getAttribute('sandbox')).not.toContain('allow-scripts')
  expect(screen.getByRole('button', { name: 'Print' })).toBeEnabled()
})

test('reports page empty state', async () => {
  mockFetch({ ...signedIn, 'GET /reports': json({ items: [] }) })
  renderRoute('/reports')
  expect(await screen.findByText('No reports yet.')).toBeInTheDocument()
})

test('report not ready shows the server message', async () => {
  mockFetch({
    ...signedIn,
    'GET /reports': json({ items: [] }),
    'GET /research/t-1': json({ ...task, status: 'running' }),
    'GET /research/t-1/report': apiError(
      409,
      'REPORT_NOT_READY',
      'The research task is running; a report is available once it has completed.',
    ),
  })
  renderRoute('/reports?task=t-1')
  expect(await screen.findByText(/a report is available once it has completed/)).toBeInTheDocument()
})

test('stock page report tab shows the latest finished run or a start button', async () => {
  mockFetch({
    ...signedIn,
    'GET /securities/NSE/INFY': json(SECURITY),
    'GET /research': json({ items: [{ ...task, status: 'failed' }], page: 1, size: 50, total: 1 }),
  })
  renderRoute('/stock/NSE/INFY?tab=report')
  expect(await screen.findByText('No report yet for INFY.')).toBeInTheDocument()
  expect(screen.getAllByRole('button', { name: 'Start full research' })).toHaveLength(2) // header + tab
})
