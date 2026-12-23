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

const item = {
  report_id: 'r-1',
  task_id: 't-1',
  version: 2,
  status: 'partial',
  error: null,
  generated_at: '2026-12-02T10:00:00Z',
  completeness: 0.5,
  citation_coverage: 1,
  analysis_period: '1Y',
  task_status: 'partial',
  security: SECURITY,
}

const section = (id: string, title: string, over: object = {}) => ({
  id,
  title,
  status: 'complete',
  unavailable_reason: null,
  explanation: null,
  explanation_method: null,
  statements: [],
  tables: [],
  charts: [],
  news: [],
  conflicts: [],
  ...over,
})

const detail = {
  ...item,
  pdf_available: true,
  report: {
    title: 'Infosys Limited (INFY) research report',
    meta: {
      company: 'Infosys Limited',
      ticker: 'INFY',
      exchange: 'NSE',
      currency: 'INR',
      analysis_period: '1Y',
      generated_at: '2026-12-02T10:00:00Z',
      data_retrieved_from: '2026-12-02T09:00:00Z',
      data_retrieved_to: '2026-12-02T09:01:00Z',
    },
    executive_summary: 'Revenue grew in the last fiscal year.',
    executive_summary_method: 'template',
    sections: [
      section('fundamental_analysis', 'B. Fundamental Analysis', {
        statements: [
          { text: 'Revenue grew 4.6%.', kind: 'calculated', topic: 'Revenue', source_ids: ['s1'] },
        ],
        tables: [
          {
            title: 'Ratios',
            columns: ['Metric', 'Value'],
            rows: [
              [
                'ROE',
                { agent: 'fundamental', label: 'ROE', value: 30, display: '30.00%', period: null },
              ],
            ],
            note: null,
          },
        ],
      }),
      section('news_and_sentiment', 'D. News and Sentiment', {
        status: 'unavailable',
        unavailable_reason: 'provider timeout after 3 attempts',
      }),
      section('conflicting_findings', 'F. Conflicting Findings', {
        conflicts: [
          {
            type: 'divergent_signals',
            topic: 'trend',
            sides: [
              { agent: 'technical', statement: 'Trend is upward' },
              { agent: 'fundamental', statement: 'Net income declined' },
            ],
            why_it_matters: 'They describe different things.',
          },
        ],
      }),
    ],
    sources: [
      {
        source_id: 's1',
        number: 1,
        source_type: 'financial_statement',
        title: 'Income statement',
        source_name: 'yfinance',
        url: 'https://fixture.test/INFY',
        published_at: null,
        retrieved_at: '2026-12-02T09:00:00Z',
        as_of: null,
      },
    ],
    completeness: 0.5,
    citation_coverage: 1,
    disclaimer: 'For research and educational purposes only. Not investment advice.',
  },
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

test('reports page lists reports with a view link and downloads', async () => {
  const { calls } = mockFetch({
    ...signedIn,
    'GET /reports': json({ items: [item] }),
    'GET /research/t-1/report': new Response('%PDF'),
  })
  const createObjectURL = vi.fn(() => 'blob:report')
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() }))
  const names: string[] = []
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    names.push(this.download)
  })
  renderRoute('/reports')

  const row = await screen.findByTestId('report-item')
  expect(row).toHaveTextContent('Infosys Limited')
  expect(row).toHaveTextContent('Partial')
  expect(within(row).getByRole('link', { name: 'View report for INFY' })).toHaveAttribute(
    'href',
    '/reports/r-1',
  )
  const user = userEvent.setup()
  await user.click(within(row).getByRole('button', { name: 'Download PDF report for INFY' }))
  await waitFor(() => expect(names).toEqual(['INFY_NSE_2026-12-02_report.pdf']))
  await user.click(within(row).getByRole('button', { name: 'Download Markdown report for INFY' }))
  await waitFor(() => expect(names[1]).toBe('INFY_NSE_2026-12-02_report.md'))
  expect(calls.filter((c) => c.path === '/research/t-1/report')).toHaveLength(2)
})

test('viewer shows section status, reasons, citations and conflicts', async () => {
  mockFetch({ ...signedIn, 'GET /reports/r-1': json(detail) })
  renderRoute('/reports/r-1')

  const news = await screen.findByTestId('section-news_and_sentiment')
  expect(news).toHaveTextContent('Not available: provider timeout after 3 attempts')
  const fundamentals = screen.getByTestId('section-fundamental_analysis')
  expect(within(fundamentals).getByText('Complete')).toBeInTheDocument()
  expect(fundamentals).toHaveTextContent('30.00%')

  const scroll = vi.fn()
  Element.prototype.scrollIntoView = scroll
  await userEvent.click(within(fundamentals).getByRole('link', { name: 'Source 1' }))
  expect(scroll).toHaveBeenCalled()
  expect(document.activeElement).toHaveAttribute('id', 'source-1')
  const source = screen.getByRole('link', { name: 'Income statement' })
  expect(source).toHaveAttribute('target', '_blank')

  const conflicts = screen.getByTestId('conflicts')
  expect(conflicts).toHaveTextContent('Trend is upward')
  expect(conflicts).toHaveTextContent('Net income declined')
  const meta = screen.getByTestId('report-meta')
  expect(meta).toHaveTextContent('Report generated')
  expect(meta).toHaveTextContent('Analysis period1Y')
  expect(meta).toHaveTextContent('Data retrieved')
  for (const name of ['Regenerate report', 'Print']) {
    expect(screen.getByRole('button', { name })).toBeEnabled()
  }
  expect(
    screen.getAllByRole('note').some((n) => n.textContent?.includes('Not investment advice.')),
  ).toBe(true)
})

test('an unknown report shows the server message', async () => {
  mockFetch({
    ...signedIn,
    'GET /reports/r-9': apiError(404, 'REPORT_NOT_FOUND', 'Report not found'),
  })
  renderRoute('/reports/r-9')
  expect(await screen.findByText(/Report not found/)).toBeInTheDocument()
})

test('reports page empty state', async () => {
  mockFetch({ ...signedIn, 'GET /reports': json({ items: [] }) })
  renderRoute('/reports')
  expect(await screen.findByText('No reports yet.')).toBeInTheDocument()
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
