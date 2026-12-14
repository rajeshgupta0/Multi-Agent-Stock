import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, vi } from 'vitest'

import type { MetricValue, TechnicalOutput } from '@/api/agents'
import { json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

import { indicatorCsv } from './csv'

vi.mock('./TechnicalPlot', () => ({
  default: ({ overlays }: { overlays: string[] }) => (
    <div data-testid="technical-plot">overlays: {overlays.join(',')}</div>
  ),
}))

beforeEach(() => resetStores())

function metric(name: string, value: number | null, extra: Partial<MetricValue> = {}): MetricValue {
  return {
    name,
    value,
    unit: 'INR',
    period: name.split('_')[1] ? `${name.split('_')[1]}d` : null,
    formula: `formula for ${name}`,
    inputs: {},
    status: value === null ? 'insufficient_data' : 'ok',
    reason: value === null ? 'needs 200 valid closes, has 120' : null,
    ...extra,
  }
}

const METHODOLOGY = [
  {
    indicator: 'SMA',
    formula: 'SMA(n)_t = mean(C_{t-n+1} … C_t)',
    period: '5, 20, 50, 200',
    notes: null,
  },
  { indicator: 'RSI', formula: 'RSI = 100 − 100/(1+RS)', period: '14', notes: 'Wilder smoothing' },
  { indicator: 'MACD', formula: 'line = EMA12 − EMA26', period: '12, 26, 9', notes: null },
  { indicator: 'Historical volatility', formula: 'σ × √252', period: '20, 60', notes: null },
  { indicator: 'Trend', formula: 'close > SMA50 AND …', period: '50', notes: null },
]

function output(overrides: Partial<TechnicalOutput> = {}): TechnicalOutput {
  return {
    agent_name: 'technical',
    agent_version: '1.0.0',
    security: { symbol: 'INFY', exchange: 'NSE', currency: 'INR' },
    analysis_period: '1Y',
    generated_at: '2026-12-02T10:00:00Z',
    inputs_summary: { last_date: '2026-12-02', valid_closes: 740 },
    metrics: [
      metric('close', 1156),
      metric('sma_20', 1120.5),
      metric('sma_50', 1180.25),
      metric('sma_200', null),
      metric('ema_12', 1150),
      metric('ema_26', 1140),
      metric('rsi_14', 72.43, { unit: 'index (0-100)' }),
      metric('macd_line', 3.552),
      metric('macd_signal', 2.1),
      metric('macd_histogram', 1.452),
      metric('hv_20', 24.13, { unit: '% annualised' }),
      metric('hv_20_median_1y', 18.2, { inputs: { regime: 'higher' } }),
      metric('trend_slope', -0.8123),
    ],
    findings: [
      {
        id: 'rsi_zone',
        title: 'RSI(14) is 72.43, in the overbought zone (>70)',
        detail: 'RSI(14) = 72.43.',
        direction: 'neutral',
        evidence: ['rsi_14'],
        confidence: 'high',
      },
    ],
    summary_text:
      'The closing price is above its 20-day SMA. These indicators describe historical conditions and are not predictions.',
    data_gaps: [],
    warnings: [],
    provenance: [
      {
        source: 'yfinance',
        source_url: null,
        retrieved_at: '2026-12-02T10:00:00Z',
        as_of_date: '2026-12-02',
      },
    ],
    status: 'completed',
    llm_used: false,
    duration_ms: 120,
    error: null,
    disclaimer: 'For research and educational purposes only. Not investment advice.',
    trend: 'mixed',
    macd_crossovers: [],
    chart_data: {
      dates: ['2026-12-01', '2026-12-02'],
      series: {
        close: [1150, 1156],
        volume: [1, 2],
        sma_20: [1120, 1120.5],
        sma_50: [1180, 1180.25],
        sma_200: [null, null],
        rsi: [70, 72.43],
        macd_line: [3.5, 3.552],
        macd_signal: [2, 2.1],
        macd_histogram: [1.5, 1.452],
        hv_20: [24, 24.13],
      },
      markers: [],
      rsi_bands: { overbought: 70, oversold: 30 },
      units: { close: 'INR' },
    },
    methodology: METHODOLOGY,
    config: {
      sma_periods: [5, 20, 50, 200].filter((p) => p !== 5),
      ema_periods: [12, 26],
      rsi_period: 14,
      macd_fast: 12,
      macd_slow: 26,
      macd_signal: 9,
      volatility_windows: [20, 60],
      trend_window: 50,
      trend_short_window: 20,
      overbought: 70,
      oversold: 30,
      volatility_regime_band_pct: 10,
    },
    ...overrides,
  }
}

function routes(result: TechnicalOutput) {
  return {
    'POST /auth/refresh': json(tokens()),
    'GET /preferences': json({
      preferred_markets: ['NSE'],
      default_exchange: null,
      analysis_period: '1Y',
      price_interval: '1d',
      theme: null,
      updated_at: '2026-12-01T00:00:00Z',
    }),
    'GET /securities/NSE/INFY': json({
      security_id: 's-1',
      symbol: 'INFY',
      exchange: 'NSE',
      name: 'Infosys Limited',
      currency: 'INR',
    }),
    'GET /watchlist': json({ items: [] }),
    'POST /agents/technical/run': json(result),
  }
}

describe('technical tab — summary cards', () => {
  it('auto-runs and shows latest value, date and plain-language status', async () => {
    const { calls } = mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=technical')

    const rsi = await screen.findByTestId('indicator-rsi_14')
    expect(rsi).toHaveTextContent('72.4')
    expect(rsi).toHaveTextContent('RSI 72.4 · Overbought zone (>70)')
    expect(rsi).toHaveTextContent('As of')
    expect(within(rsi).getByRole('tooltip', { hidden: true })).toHaveTextContent(
      'RSI = 100 − 100/(1+RS)',
    )
    expect(within(rsi).getByRole('tooltip', { hidden: true })).toHaveTextContent('Period: 14d')

    expect(screen.getByTestId('indicator-sma_20')).toHaveTextContent('₹1,120.50')
    expect(screen.getByTestId('indicator-sma_20')).toHaveTextContent('Close above')
    expect(screen.getByTestId('indicator-sma_50')).toHaveTextContent('Close below')
    expect(screen.getByTestId('indicator-macd')).toHaveTextContent('Above signal (2.100)')
    expect(screen.getByTestId('indicator-hv_20')).toHaveTextContent('24.1%')
    expect(screen.getByTestId('indicator-hv_20')).toHaveTextContent(
      'Higher than 1-year median (18.2%)',
    )
    expect(screen.getByTestId('indicator-trend')).toHaveTextContent('Mixed')

    const run = calls.find((c) => c.path === '/agents/technical/run')
    expect(run?.init?.body).toBe(JSON.stringify({ exchange: 'NSE', symbol: 'INFY', period: '1Y' }))

    expect(screen.getByText('RSI(14) is 72.43, in the overbought zone (>70)')).toBeInTheDocument()
    expect(screen.getByTestId('technical-explanation')).toHaveTextContent('not predictions')
    const explanation = screen.getByRole('region', { name: 'Explanation' })
    expect(within(explanation).getByRole('note')).toHaveTextContent(
      'For research and educational purposes only. Not investment advice.',
    )
  })

  it('shows insufficient-data states per indicator, never a blank chart', async () => {
    mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=technical')
    const sma200 = await screen.findByTestId('indicator-sma_200')
    expect(sma200).toHaveTextContent('Insufficient data')
    expect(sma200).toHaveTextContent('needs 200 valid closes, has 120')

    const user = userEvent.setup()
    await user.click(screen.getByRole('checkbox', { name: 'SMA 200' }))
    expect(await screen.findByTestId('insufficient-charts')).toHaveTextContent(
      'SMA 200: insufficient data (needs 200 valid closes, has 120)',
    )
    expect(screen.getByTestId('technical-plot')).toHaveTextContent('sma_20,sma_50,sma_200')
  })

  it('omits panels without data and says so', async () => {
    const out = output()
    if (out.chart_data) {
      out.chart_data.series.rsi = [null, null]
      out.chart_data.series.macd_line = [null, null]
    }
    mockFetch(routes(out))
    renderRoute('/stock/NSE/INFY?tab=technical')
    const notices = await screen.findByTestId('insufficient-charts')
    expect(notices).toHaveTextContent('RSI chart not shown: insufficient data for this period.')
    expect(notices).toHaveTextContent('MACD chart not shown')
  })

  it('shows a clear message when there are no valid closes at all', async () => {
    const out = output({
      status: 'failed',
      error: 'no valid closes',
      chart_data: null,
      metrics: [
        metric('close', null, { reason: 'needs 1 valid closes, has 0' }),
        metric('rsi_14', null, { reason: 'needs 15 valid closes, has 0' }),
      ],
    })
    mockFetch(routes(out))
    renderRoute('/stock/NSE/INFY?tab=technical')
    expect(
      await screen.findByText('Insufficient data: no valid closing prices for this period.'),
    ).toBeInTheDocument()
    expect(screen.getByTestId('indicator-rsi_14')).toHaveTextContent('needs 15 valid closes, has 0')
  })

  it('opens the methodology drawer listing every formula', async () => {
    mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=technical')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Methodology' }))
    const dialog = screen.getByRole('dialog', { name: 'Methodology' })
    for (const m of METHODOLOGY) expect(dialog).toHaveTextContent(m.formula)
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('indicator CSV export', () => {
  it('writes one row per date with empty cells for missing values', () => {
    const csv = indicatorCsv({
      dates: ['2026-12-01', '2026-12-02'],
      series: { close: [1150, 1156], sma_200: [null, null] },
      markers: [],
      rsi_bands: {},
      units: { close: 'INR' },
    })
    expect(csv).toBe('date,close (INR),sma_200\n2026-12-01,1150,\n2026-12-02,1156,\n')
  })
})
