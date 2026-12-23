import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState, type ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, vi } from 'vitest'

import { ErrorBoundary } from '@/components/ErrorBoundary'
import { OfflineBanner } from '@/components/OfflineBanner'
import { Modal } from '@/components/ui/Modal'
import { Tabs } from '@/components/ui/Tabs'
import { VirtualTable } from '@/components/ui/Table'
import { apiError, json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

vi.mock('@/features/compare/CompareChart', () => ({
  default: ({ series }: { series: { key: string; values: number[] }[] }) => (
    <div data-testid="compare-chart">
      {series.map((s) => `${s.key}:${s.values.length}`).join(' ')}
    </div>
  ),
}))

beforeEach(() => resetStores())

const PREFS = {
  preferred_markets: ['NSE'],
  default_exchange: null,
  analysis_period: '1Y',
  price_interval: '1d',
  theme: null,
  updated_at: '2026-12-01T00:00:00Z',
  onboarded_at: '2026-12-01T00:00:00Z',
}
const signedIn = {
  'POST /auth/refresh': json(tokens()),
  'GET /preferences': json(PREFS),
  'GET /watchlist': json({ items: [] }),
}
const INFY = {
  security_id: 's-1',
  symbol: 'INFY',
  exchange: 'NSE' as const,
  name: 'Infosys Limited',
  currency: 'INR',
}
const TCS = {
  security_id: 's-2',
  symbol: 'TCS',
  exchange: 'NSE' as const,
  name: 'Tata Consultancy Services',
  currency: 'INR',
}
const AAPL = {
  security_id: 's-3',
  symbol: 'AAPL',
  exchange: 'NASDAQ' as const,
  name: 'Apple Inc.',
  currency: 'USD',
}

const summary = {
  generated_at: '2026-12-10T10:00:00Z',
  watchlist: [
    {
      item_id: 'w1',
      security: INFY,
      currency: 'INR',
      last_close: 110,
      last_trade_date: '2026-12-09',
      previous_close: 100,
      change_pct: 10,
      sparkline: { dates: ['2026-12-08', '2026-12-09'], closes: [100, 110] },
      source: 'yfinance',
      retrieved_at: '2026-12-09T12:00:00Z',
      is_stale: true,
      reason: null,
    },
    {
      item_id: 'w2',
      security: TCS,
      currency: 'INR',
      last_close: null,
      last_trade_date: null,
      previous_close: null,
      change_pct: null,
      sparkline: null,
      source: null,
      retrieved_at: null,
      is_stale: false,
      reason: 'no_stored_prices',
    },
  ],
  recent_research: [
    {
      task_id: 't-1',
      status: 'completed',
      analysis_period: '1Y',
      requested_agents: [],
      started_at: null,
      completed_at: null,
      error: null,
      created_at: '2026-12-09T10:00:00Z',
      security: INFY,
    },
  ],
  recent_reports: [
    {
      task_id: 't-1',
      report_id: 'r-1',
      status: 'generated',
      generated_at: '2026-12-09T11:00:00Z',
      security: INFY,
    },
  ],
  freshness: {
    oldest_retrieved_at: '2026-12-09T12:00:00Z',
    newest_retrieved_at: '2026-12-09T12:00:00Z',
    stale_count: 1,
    missing_count: 1,
    total: 2,
  },
}

test('workspace dashboard: watchlist cards, sparkline text alternative, freshness, recents', async () => {
  mockFetch({ ...signedIn, 'GET /workspace/summary': json(summary) })
  renderRoute('/workspace')
  const cards = await screen.findAllByTestId('watch-card')
  expect(cards).toHaveLength(2)
  const [infy, tcs] = cards
  if (!infy || !tcs) throw new Error('cards missing')
  expect(within(infy).getByText('₹110.00')).toBeInTheDocument()
  expect(within(infy).getByText('+10.00%')).toBeInTheDocument()
  expect(within(infy).getByText('Stale')).toBeInTheDocument()
  expect(
    within(infy).getByRole('img', { name: /INFY recent closes: 2 daily closes/ }),
  ).toBeInTheDocument()
  expect(
    within(infy).getByRole('button', { name: 'Start full research for INFY' }),
  ).toBeInTheDocument()
  expect(within(tcs).getByText(/Not available: no stored prices yet/)).toBeInTheDocument()
  expect(screen.getByText('1 stale · 1 without prices')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'INFY · 1Y' })).toHaveAttribute('href', '/research/t-1')
  expect(screen.getByRole('link', { name: 'INFY report' })).toHaveAttribute('href', '/reports/r-1')
})

const compareBody = {
  currency: 'INR',
  period: '1Y',
  dates: ['2026-01-02', '2026-01-05'],
  price_basis: 'adjusted close where available, else close',
  note: null,
  series: [
    {
      key: 'NSE:INFY',
      security: INFY,
      bars: 2,
      source: 'yfinance',
      retrieved_at: '2026-12-09T12:00:00Z',
      served_from: 'cache',
      rebased: [100, 110],
      period_change_pct: 10,
      task_id: 't-1',
      task_period: '1Y',
      task_completed_at: '2026-12-09T10:00:00Z',
      metrics: [
        { agent: 'risk', name: 'max_drawdown_pct', value: -40.43, unit: '%', reason: null },
      ],
    },
    {
      key: 'NSE:TCS',
      security: TCS,
      bars: 2,
      source: 'yfinance',
      retrieved_at: '2026-12-09T12:00:00Z',
      served_from: 'cache',
      rebased: [100, 95],
      period_change_pct: -5,
      task_id: null,
      task_period: null,
      task_completed_at: null,
      metrics: [
        {
          agent: 'risk',
          name: 'max_drawdown_pct',
          value: null,
          unit: null,
          reason: 'no completed research run',
        },
      ],
    },
  ],
}

test('compare: rebased chart with data table, metrics with reasons, on-demand option', async () => {
  mockFetch({ ...signedIn, 'GET /compare': json(compareBody) })
  renderRoute('/compare?s=NSE:INFY,NSE:TCS&period=1Y')
  expect(await screen.findByTestId('compare-chart')).toHaveTextContent('NSE:INFY:2 NSE:TCS:2')
  expect(screen.getByText('Show chart data as a table')).toBeInTheDocument()
  const table = screen.getByRole('table', { name: /Key metrics/ })
  expect(within(table).getByText('Maximum drawdown')).toBeInTheDocument()
  expect(within(table).getByText('-40.43%')).toBeInTheDocument()
  expect(within(table).getByText('no completed research run')).toBeInTheDocument()
  expect(within(table).getByText('+10.00%')).toBeInTheDocument()
  expect(
    screen.getByRole('button', { name: 'Run Technical and Risk agents now' }),
  ).toBeInTheDocument()
})

test('compare: currencies cannot be mixed (picker blocks it, server error shown)', async () => {
  mockFetch({
    ...signedIn,
    'GET /securities/search': json({
      query: 'a',
      results: [
        { ...AAPL, match: 'symbol', score: 1 },
        { ...TCS, match: 'symbol', score: 1 },
      ],
    }),
    'GET /compare': apiError(
      422,
      'CURRENCY_MISMATCH',
      'Securities quoted in different currencies cannot be compared side by side.',
    ),
  })
  renderRoute('/compare')
  expect(await screen.findByText('Pick at least two securities to compare.')).toBeInTheDocument()
  const user = userEvent.setup()
  await user.type(screen.getByLabelText(/Add a security/), 'a')
  await user.click(await screen.findByRole('button', { name: 'Add TCS (NSE) to the comparison' }))
  await user.type(screen.getByLabelText(/Add a security/), 'a')
  expect(
    await screen.findByRole('button', { name: 'AAPL: quoted in USD; this comparison is in INR' }),
  ).toBeDisabled()
  cleanupAndRender('/compare?s=NSE:INFY,NASDAQ:AAPL')
  expect(await screen.findByText(/cannot be compared side by side/)).toBeInTheDocument()
})

function cleanupAndRender(path: string) {
  document.body.innerHTML = ''
  renderRoute(path)
}

test('onboarding modal on first login saves preferences and closes', async () => {
  const { calls } = mockFetch({
    ...signedIn,
    'GET /preferences': json({ ...PREFS, onboarded_at: null }),
    'PUT /preferences': (init) =>
      json({ ...PREFS, ...JSON.parse(String(init?.body)), onboarded_at: '2026-12-10T00:00:00Z' }),
    'GET /workspace/summary': json({
      ...summary,
      watchlist: [],
      recent_research: [],
      recent_reports: [],
    }),
  })
  renderRoute('/workspace')
  const dialog = await screen.findByRole('dialog', { name: 'Welcome to StockSage' })
  const user = userEvent.setup()
  await user.click(within(dialog).getByLabelText('NYSE'))
  await user.click(within(dialog).getByLabelText('3Y'))
  await user.click(within(dialog).getByRole('button', { name: 'Save preferences' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  const put = calls.find((c) => c.method === 'PUT' && c.path === '/preferences')
  expect(JSON.parse(String(put?.init?.body))).toMatchObject({
    preferred_markets: ['NSE', 'NYSE'],
    analysis_period: '3Y',
  })
})

test('glossary and methodology pages', async () => {
  mockFetch({})
  renderRoute('/glossary')
  for (const term of [
    'OHLCV',
    'SMA',
    'EMA',
    'RSI',
    'MACD',
    'Volatility',
    'Drawdown',
    'P/E ratio',
    'P/B ratio',
    'ROE',
    'VaR',
    'Sentiment',
  ]) {
    expect(await screen.findByRole('link', { name: term })).toHaveAttribute(
      'href',
      expect.stringMatching(/^#/),
    )
  }
  cleanupAndRender('/about')
  const toggle = await screen.findByRole('button', { name: 'Show calculation reference' })
  await userEvent.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  expect(document.getElementById('calc-doc')?.querySelectorAll('h2,h3').length).toBeGreaterThan(3)
  expect(
    screen.getAllByText('For research and educational purposes only. Not investment advice.')
      .length,
  ).toBeGreaterThan(0)
})

test('404 and 500 pages', async () => {
  mockFetch({})
  renderRoute('/does/not/exist')
  expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  cleanupAndRender('/500')
  expect(await screen.findByRole('heading', { name: 'Something went wrong' })).toBeInTheDocument()
})

test('error boundary shows the 500 view instead of a blank page', () => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  function Boom(): never {
    throw new Error('boom')
  }
  render(
    <MemoryWrap>
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>
    </MemoryWrap>,
  )
  expect(screen.getByRole('heading', { name: 'Something went wrong' })).toBeInTheDocument()
})

function MemoryWrap({ children }: { children: ReactNode }) {
  // ServerErrorView renders a <Link>; give it a router.
  return <MemoryRouter>{children}</MemoryRouter>
}

test('offline banner follows the browser connection state', () => {
  const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
  render(<OfflineBanner />)
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
  online.mockReturnValue(false)
  act(() => {
    window.dispatchEvent(new Event('offline'))
  })
  expect(screen.getByRole('status')).toHaveTextContent('You are offline')
})

test('modal traps focus, closes on Escape and restores focus', async () => {
  function Harness() {
    const [open, setOpen] = useState(false)
    return (
      <>
        <button onClick={() => setOpen(true)}>Open</button>
        <Modal open={open} title="Dialog" onClose={() => setOpen(false)}>
          <button>First</button>
          <button>Last</button>
        </Modal>
      </>
    )
  }
  render(<Harness />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Open' }))
  expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()
  await user.tab()
  expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus()
  await user.tab()
  expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()
  await user.keyboard('{Escape}')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus()
})

test('tabs support arrow keys; virtual table renders only visible rows', async () => {
  function Harness() {
    const [v, setV] = useState<'a' | 'b'>('a')
    return (
      <Tabs
        label="Demo"
        tabs={[
          { id: 'a', label: 'A' },
          { id: 'b', label: 'B' },
        ]}
        value={v}
        onChange={setV}
      >
        panel {v}
      </Tabs>
    )
  }
  render(<Harness />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('tab', { name: 'A' }))
  await user.keyboard('{ArrowRight}')
  expect(screen.getByRole('tab', { name: 'B' })).toHaveAttribute('aria-selected', 'true')
  expect(screen.getByRole('tabpanel')).toHaveTextContent('panel b')

  const rows = Array.from({ length: 1000 }, (_, i) => ({ i }))
  render(
    <VirtualTable
      caption="Big"
      rows={rows}
      rowKey={(r) => String(r.i)}
      columns={[{ key: 'i', header: 'Index', cell: (r) => `row ${r.i}` }]}
      height={360}
    />,
  )
  const region = screen.getByRole('region', { name: 'Big (scrollable, 1000 rows)' })
  expect(within(region).getAllByText(/^row /).length).toBeLessThan(40)
  fireEvent.scroll(region, { target: { scrollTop: 36 * 500 } })
  expect(within(region).getByText('row 500')).toBeInTheDocument()
})

test('fundamentals tab shows ratios with formula tooltips, history, peers and gaps', async () => {
  const metric = (name: string, value: number | null, unit: string) => ({
    name,
    value,
    unit,
    period: 'FY2026',
    formula: `formula of ${name}`,
    inputs: {},
    status: value === null ? 'unavailable' : 'ok',
    reason: value === null ? 'provider returned no balance sheet' : null,
  })
  mockFetch({
    ...signedIn,
    'GET /securities/NSE/INFY': json(INFY),
    'POST /agents/fundamental/run': json({
      agent_name: 'fundamental',
      agent_version: '1',
      security: INFY,
      analysis_period: '1Y',
      generated_at: '2026-12-10T10:00:00Z',
      inputs_summary: {},
      metrics: [
        metric('pe_ratio', 24.31, 'x'),
        metric('roe', 29.8, '%'),
        metric('debt_to_equity', null, 'x'),
      ],
      findings: [
        {
          id: 'roe',
          title: 'ROE was 29.8%',
          detail: '',
          direction: 'positive',
          evidence: [],
          confidence: 'high',
        },
      ],
      summary_text: 'Infosys reported ROE of 29.8%.',
      data_gaps: [
        {
          field: 'debt_to_equity',
          reason: 'provider returned no balance sheet',
          impact: 'not shown',
        },
      ],
      warnings: [],
      provenance: [
        {
          source: 'yfinance',
          source_url: null,
          retrieved_at: '2026-12-10T09:00:00Z',
          as_of_date: null,
        },
      ],
      status: 'partial',
      llm_used: false,
      duration_ms: 10,
      error: null,
      disclaimer: 'x',
      history: [
        {
          metric: 'roe',
          unit: '%',
          higher_is_better: true,
          values: [
            { period_end: '2026-03-31', value: 29.8 },
            { period_end: '2025-03-31', value: 31.2 },
          ],
          change_pct: -4.49,
          direction: 'declining',
        },
      ],
      peer_comparison: {
        peers: [{ symbol: 'TCS', exchange: 'NSE', name: null, metrics: { roe: 50.1 } }],
        peers_with_data: { roe: 1 },
        company: { roe: 29.8 },
        peer_median: { roe: 50.1 },
        position: { roe: 'below' },
        note: null,
      },
      currency_check: null,
    }),
  })
  renderRoute('/stock/NSE/INFY?tab=fundamentals')
  const pe = await screen.findByTestId('fundamental-metric-pe_ratio')
  expect(pe).toHaveTextContent('24.31×')
  expect(
    within(pe).getByRole('button', { name: 'How P/E ratio is calculated' }),
  ).toBeInTheDocument()
  expect(screen.getByTestId('fundamental-metric-debt_to_equity')).toHaveTextContent('Not available')
  expect(screen.getByRole('table', { name: 'Reported history (newest first)' })).toHaveTextContent(
    'declining',
  )
  expect(screen.getByRole('table', { name: /Compared with 1 peer/ })).toHaveTextContent('50.10')
  expect(screen.getByText(/Debt to equity: provider returned no balance sheet/)).toBeInTheDocument()
})
