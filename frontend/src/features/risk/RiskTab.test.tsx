import { screen, within } from '@testing-library/react'
import { beforeEach, vi } from 'vitest'

import type { MetricValue, RiskOutput } from '@/api/agents'
import { json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

vi.mock('./RiskCharts', () => ({
  default: () => <div data-testid="risk-charts" />,
}))

beforeEach(() => resetStores())

const DISCLAIMER = 'For research and educational purposes only. Not investment advice.'

function metric(name: string, value: number | null, unit: string, formula: string): MetricValue {
  return {
    name,
    value,
    unit,
    period: null,
    formula,
    inputs: {},
    status: value === null ? 'insufficient_data' : 'ok',
    reason: value === null ? 'needs 60 overlapping returns, has 40' : null,
  }
}

function output(overrides: Partial<RiskOutput> = {}): RiskOutput {
  return {
    agent_name: 'risk',
    agent_version: '1.0.0',
    security: { symbol: 'INFY', exchange: 'NSE', currency: 'INR' },
    analysis_period: '1Y',
    generated_at: '2026-12-02T10:00:00Z',
    inputs_summary: {},
    metrics: [
      metric('volatility_annualised', 24.5, '% annualised', 'std(r) x sqrt(252) x 100'),
      metric('max_drawdown_pct', -25, '%', 'min(C_t / max(C_0..C_t) - 1) x 100'),
      metric('var_95_1d_pct', 2.31, '% (1-day, historical)', '-quantile(r, 0.05) x 100'),
      metric('beta', null, 'ratio', 'cov(r_s, r_b) / var(r_b)'),
    ],
    findings: [],
    summary_text: 'Over the period the maximum drawdown was 25.00%.',
    data_gaps: [],
    warnings: [],
    provenance: [],
    status: 'partial',
    llm_used: false,
    duration_ms: 80,
    error: null,
    disclaimer: DISCLAIMER,
    drawdown: {
      max_drawdown: -0.25,
      peak_date: '2026-03-02',
      peak_close: 120,
      trough_date: '2026-03-03',
      trough_close: 90,
      recovery_date: '2026-03-05',
      recovered: true,
      peak_to_trough_days: 1,
      peak_to_recovery_days: 3,
      reason: null,
    },
    drawdown_chart: { dates: [], drawdown: [], close: [] },
    return_histogram: null,
    risk_flags: [
      {
        id: 'low_flag',
        category: 'sector',
        severity: 'low',
        title: 'IT services: client concentration',
        detail: 'General sector consideration.',
        evidence: [],
        general: true,
      },
      {
        id: 'drawdown_severe',
        category: 'market',
        severity: 'high',
        title: 'Severe maximum drawdown (-25.00%)',
        detail: 'Below the -30% threshold.',
        evidence: ['max_drawdown_pct'],
        general: false,
      },
    ],
    cross_agent_conflicts: [
      {
        rule_id: 'trend_up_vs_profit_down',
        title: 'Price trend vs profitability',
        finding_a: { agent: 'technical', statement: 'Price trend is upward', metrics: {} },
        finding_b: {
          agent: 'fundamental',
          statement: 'Net income declined year over year',
          metrics: {},
        },
        note: 'Both can hold at once.',
      },
    ],
    scenarios: [
      {
        title: 'Continued volatility',
        description: 'If volatility remains elevated, drawdowns could stay deep.',
        based_on: ['drawdown_severe'],
        method: 'template',
      },
    ],
    data_confidence: {
      level: 'medium',
      score: 62,
      components: [{ name: 'Price data', points: 30, max_points: 30, detail: 'quality score 100' }],
    },
    limitations: ['news agent did not complete: no news source configured'],
    sector_considerations: [],
    agent_statuses: { fundamental: 'completed', technical: 'completed', news_sentiment: 'failed' },
    benchmark: { symbol: '^NSEI', name: 'NIFTY 50', reason: null },
    methodology: [],
    ...overrides,
  }
}

function routes(result: RiskOutput) {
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
    'POST /agents/risk/run': json(result),
  }
}

describe('risk tab', () => {
  it('runs the agent and shows metric cards with formula tooltips', async () => {
    const { calls } = mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=risk')

    const mdd = await screen.findByTestId('risk-metric-max_drawdown_pct')
    expect(mdd).toHaveTextContent('-25.00%')
    expect(within(mdd).getByRole('tooltip', { hidden: true })).toHaveTextContent('max(C_0..C_t)')
    expect(screen.getByTestId('risk-metric-var_95_1d_pct')).toHaveTextContent('−2.31%')
    const beta = screen.getByTestId('risk-metric-beta')
    expect(beta).toHaveTextContent('Not available')
    expect(beta).toHaveTextContent('needs 60 overlapping returns')

    const run = calls.find((c) => c.path === '/agents/risk/run')
    expect(run?.init?.body).toBe(JSON.stringify({ exchange: 'NSE', symbol: 'INFY', period: '1Y' }))

    expect(screen.getByTestId('drawdown-dates')).toHaveTextContent('Recovered to the prior peak')
    expect(screen.getByTestId('confidence')).toHaveTextContent('Data confidence: medium (62/100)')
    expect(
      within(screen.getByRole('region', { name: 'Summary and limitations' })).getByRole('note'),
    ).toHaveTextContent(DISCLAIMER)
  })

  it('groups flags by severity, high first, and labels general considerations', async () => {
    mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=risk')
    const high = await screen.findByRole('region', { name: 'high severity' })
    expect(within(high).getByTestId('flag-drawdown_severe')).toBeInTheDocument()
    const low = screen.getByRole('region', { name: 'low severity' })
    expect(within(low).getByTestId('flag-low_flag')).toHaveTextContent('General consideration')
    expect(high.compareDocumentPosition(low) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('shows cross-agent conflicts in two columns with agent names', async () => {
    mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=risk')
    const table = await screen.findByTestId('risk-conflicts')
    const headers = within(table).getAllByRole('columnheader')
    expect(headers.map((h) => h.textContent)).toEqual(['Finding A (agent)', 'Finding B (agent)'])
    const cells = within(table).getAllByRole('cell')
    expect(cells[0]).toHaveTextContent('Price trend is upward(Technical)')
    expect(cells[1]).toHaveTextContent('Net income declined year over year(Fundamental)')
  })

  it('lists scenarios and limitations', async () => {
    mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=risk')
    expect(await screen.findByTestId('scenario')).toHaveTextContent('Continued volatility')
    expect(screen.getByTestId('limitations')).toHaveTextContent('news agent did not complete')
  })
})
