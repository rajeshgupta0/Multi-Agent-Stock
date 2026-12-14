import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, vi } from 'vitest'

import { json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

// Plotly needs a real browser; the chart itself is covered by the Playwright e2e test.
vi.mock('./PlotlyChart', () => ({
  default: ({ bars, currency }: { bars: unknown[]; currency: string }) => (
    <div data-testid="plotly-mock">
      {bars.length} bars in {currency}
    </div>
  ),
}))

beforeEach(() => resetStores())

const SECURITY = {
  security_id: 's-1',
  symbol: 'INFY',
  exchange: 'NSE',
  name: 'Infosys Limited',
  currency: 'INR',
  provider_symbol: 'INFY.NS',
  country: 'IN',
  sector: null,
  industry: null,
  isin: 'INE009A01021',
  is_active: true,
  source: 'nse_equity_list',
  source_url: null,
  retrieved_at: '2026-12-02T12:00:00Z',
}

const PROV = {
  source: 'yfinance',
  source_url: 'https://finance.yahoo.com/quote/INFY.NS',
  retrieved_at: '2026-12-02T10:15:00Z',
}

function bar(date: string, close: number | null, flags: string[] = []) {
  return { date, open: 100, high: 110, low: 90, close, adj_close: close, volume: 1_000_000, flags }
}

function prices(period: string, stale = false) {
  return {
    security: {
      security_id: 's-1',
      symbol: 'INFY',
      exchange: 'NSE',
      name: 'Infosys Limited',
      currency: 'INR',
    },
    period,
    interval: '1d',
    start: '2025-12-01',
    end: '2026-12-02',
    currency: 'INR',
    price_basis: 'raw',
    bars: [
      bar('2026-11-30', 100),
      bar('2026-12-01', null, ['missing_close']),
      bar('2026-12-02', 105),
    ],
    summary: {
      last_close: 105,
      last_close_date: '2026-12-02',
      previous_close: 100,
      previous_close_date: '2026-11-30',
      change: 5,
      change_pct: 5,
      reason: null,
    },
    validation: {
      total_rows: 3,
      valid_rows: 2,
      missing_columns: [],
      invalid_dates: [],
      was_unsorted: false,
      duplicates: [],
      missing: { close: ['2026-12-01'] },
      inconsistent: [],
      extreme_moves: [],
      gaps: [],
      quality_score: 66,
      is_usable: { usable: true, reason: '2 of 3 rows usable for calculations' },
    },
    provenance: PROV,
    freshness: { last_trade_date: '2026-12-02', age_hours: 1, is_stale: stale, stale_after: null },
    served_from: 'provider',
    notes: [],
  }
}

const PROFILE = {
  available: true,
  reason: null,
  profile: {
    name: 'Infosys Limited',
    description: null,
    sector: 'Technology',
    industry: 'IT Services',
    exchange: 'NSE',
    country: 'India',
    website: null,
    employees: null,
    market_cap: 4_68_25_62_92_86_40,
    shares_outstanding: null,
    currency: 'INR',
  },
  unavailable_fields: ['description', 'website', 'employees', 'shares_outstanding'],
  provenance: PROV,
  freshness: { last_trade_date: null, age_hours: 1, is_stale: false, stale_after: null },
  served_from: 'provider',
}

const FINANCIALS = {
  statement: 'income',
  period: 'annual',
  available: true,
  reason: null,
  currency: 'INR',
  reported_currency: 'INR',
  unit: 'absolute',
  scale: 1,
  canonical_items: ['total_revenue', 'net_income', 'eps_diluted'],
  periods: [
    {
      fiscal_period_end: '2026-03-31',
      items: { total_revenue: 1_62_99_00_00_000, net_income: null, eps_diluted: 64.5 },
      unavailable_items: ['net_income'],
      derived_items: {},
      validation_flags: [],
    },
  ],
  unavailable_items: ['net_income'],
  validation_flags: [],
  provenance: PROV,
  served_from: 'provider',
  notes: [],
}

function routes(overrides: Record<string, unknown> = {}) {
  return {
    'POST /auth/refresh': json(tokens()),
    'GET /preferences': json({
      preferred_markets: ['NSE', 'BSE'],
      default_exchange: null,
      analysis_period: '3Y',
      price_interval: '1d',
      theme: null,
      updated_at: '2026-12-01T00:00:00Z',
    }),
    'GET /securities/NSE/INFY': json(SECURITY),
    'GET /securities/NSE/INFY/prices': (_: RequestInit | undefined, url: string) => {
      const u = new URL(url)
      return json(
        prices(u.searchParams.get('period') ?? '1Y', u.searchParams.get('refresh') === 'true'),
      )
    },
    'GET /securities/NSE/INFY/profile': json(PROFILE),
    'GET /securities/NSE/INFY/financials': json(FINANCIALS),
    'GET /watchlist': json({ items: [] }),
    ...overrides,
  } as Parameters<typeof mockFetch>[0]
}

describe('stock page — overview', () => {
  it('renders header, chart, tables, quality and provenance', async () => {
    const { calls } = mockFetch(routes())
    renderRoute('/stock/NSE/INFY')

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Infosys Limited' }),
    ).toBeInTheDocument()
    expect((await screen.findAllByText('₹105.00'))[0]).toBeInTheDocument()
    expect(screen.getByText(/\+₹5\.00 \(\+5\.00%\)/)).toBeInTheDocument()
    expect(screen.getByText('Technology / IT Services')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add INFY (NSE) to watchlist' })).toBeInTheDocument()

    // Period defaults to the user's preference (3Y) and is shown as selected.
    expect(await screen.findByRole('radio', { name: '3Y' })).toHaveAttribute('aria-checked', 'true')
    expect(calls.some((c) => c.path === '/securities/NSE/INFY/prices')).toBe(true)

    expect(await screen.findByTestId('plotly-mock')).toHaveTextContent('3 bars in INR')

    // Flagged row is highlighted and explained.
    const flagged = screen.getAllByRole('row').find((r) => r.getAttribute('data-flagged'))
    expect(flagged).toBeDefined()
    expect(within(flagged as HTMLElement).getByTitle(/No closing price/)).toBeInTheDocument()

    // Data quality
    expect(screen.getByText('66')).toBeInTheDocument()

    // Financials with INR crore formatting and explicit "Not available"
    expect(await screen.findByText('₹16,299.00 Cr')).toBeInTheDocument()
    const fin = screen.getByRole('region', { name: 'Financial statements' })
    expect(within(fin).getByText('Not available')).toBeInTheDocument()
    expect(within(fin).getByText('₹64.50')).toBeInTheDocument()

    // Market cap in the profile card
    expect(screen.getByText('₹4,68,256.29 Cr')).toBeInTheDocument()

    // Provenance on every block
    const provenance = screen.getAllByTestId('provenance')
    expect(provenance.length).toBeGreaterThanOrEqual(4)
    expect(provenance[0]).toHaveTextContent('Source: yfinance')
    expect(provenance[0]).toHaveTextContent('Retrieved:')
    expect(provenance[0]).toHaveTextContent('Last trading day:')
  })

  it('changes period and refreshes with refresh=true, showing the stale badge', async () => {
    const { calls } = mockFetch(routes())
    renderRoute('/stock/NSE/INFY')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('radio', { name: '1M' }))
    await waitFor(() =>
      expect(calls.some((c) => c.path.endsWith('/prices') && c.init !== undefined)).toBe(true),
    )
    await waitFor(() =>
      expect(screen.getByRole('radio', { name: '1M' })).toHaveAttribute('aria-checked', 'true'),
    )

    const prices = screen.getByRole('region', { name: 'Price history' })
    await user.click(within(prices).getByRole('button', { name: 'Refresh data' }))
    expect(await within(prices).findByText('Stale data')).toBeInTheDocument()
  })

  it('switches tabs with the keyboard', async () => {
    mockFetch(routes())
    renderRoute('/stock/NSE/INFY')
    const user = userEvent.setup()
    const overview = await screen.findByRole('tab', { name: 'Overview' })
    overview.focus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'Technical' })).toHaveAttribute('aria-selected', 'true')
    expect(
      within(screen.getByRole('tabpanel')).getByRole('button', { name: 'Run technical analysis' }),
    ).toBeInTheDocument()
    await user.keyboard('{End}')
    expect(screen.getByRole('tab', { name: 'Report' })).toHaveFocus()
  })

  it('reports an unknown company', async () => {
    mockFetch(routes({ 'GET /securities/NSE/INFY': undefined }))
    renderRoute('/stock/NSE/NOPE')
    expect(await screen.findByText(/No listed company NOPE was found on NSE/)).toBeInTheDocument()
  })
})
