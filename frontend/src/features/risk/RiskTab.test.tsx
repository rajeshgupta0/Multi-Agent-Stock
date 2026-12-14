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

  it('shows the Module 6 sections: overall level, volatility, drawdown, risks, scenarios', async () => {
    mockFetch(routes(output(MODULE6)))
    renderRoute('/stock/NSE/INFY?tab=risk')

    const overall = await screen.findByTestId('overall-risk')
    expect(overall).toHaveTextContent('Overall historical risk: moderate')
    expect(overall).toHaveTextContent('5 of 10 points')
    expect(within(overall).getAllByRole('row')).toHaveLength(5) // header + 4 components

    const hv = screen.getByTestId('volatility-panel')
    expect(hv).toHaveTextContent('32.92%')
    expect(hv).toHaveTextContent('relatively high')
    expect(hv).toHaveTextContent('Compared with NIFTY 50 over the same dates: 14.93%')

    const mdd = screen.getByTestId('mdd-card')
    expect(mdd).toHaveTextContent('-40.43%')
    expect(mdd).toHaveTextContent('Historical downside risk: high')
    expect(screen.getByTestId('mdd-recovery')).toHaveTextContent('not recovered within the period')

    const fin = screen.getByTestId('financial-risks')
    const groups = within(fin).getAllByRole('region').map((r) => r.getAttribute('aria-label'))
    expect(groups).toEqual(['Identified', 'Cannot confirm', 'Not identified'])
    expect(screen.getByTestId('fin-reduced_cash_flow')).toHaveTextContent('medium')
    expect(screen.getByTestId('fin-reduced_cash_flow')).toHaveTextContent('Evidence (1)')

    const sector = screen.getByTestId('sector-risks')
    expect(within(sector).getByText('Supported by news')).toBeInTheDocument()
    expect(within(sector).getByText('General consideration')).toBeInTheDocument()
    expect(within(sector).getByRole('link', { name: 'Regulator opens probe' })).toHaveAttribute(
      'href',
      'https://example.com/probe',
    )

    const cards = screen.getAllByTestId('scenario')
    expect(cards).toHaveLength(3)
    for (const c of cards) expect(c).toHaveTextContent('Hypothetical scenario, not a forecast.')

    expect(screen.getByTestId('conflicting-findings')).toHaveTextContent('Divergent signals')
    expect(screen.getByTestId('col-known')).toHaveTextContent('Annualised historical volatility')
    expect(screen.getByTestId('col-uncertain')).toHaveTextContent('Upward price trend')
    expect(screen.getByTestId('col-missing')).toHaveTextContent('News analysis unavailable')
    // financial and sector flags are not repeated in the flags card
    expect(screen.queryByTestId('flag-low_flag')).not.toBeInTheDocument()
  })
})

const MODULE6: Partial<RiskOutput> = {
  historical_volatility: {
    available: true,
    reason: null,
    period_start: '2025-12-15',
    period_end: '2026-12-14',
    n_returns: 245,
    daily_std: 0.020736,
    annualised_hv: 32.9175,
    daily_std_simple: 0.0207,
    annualised_hv_simple: 32.85,
    rolling_20d: 34.06,
    rolling_60d: 32.88,
    benchmark_symbol: '^NSEI',
    benchmark_name: 'NIFTY 50',
    benchmark_hv: 14.9335,
    benchmark_reason: null,
    own_median_hv: 32.8,
    own_median_reason: null,
    label: 'relatively high',
    label_basis: 'benchmark',
    label_reason: '32.92% vs 14.93% for the benchmark index over the same dates: ratio 2.20',
    return_basis: 'log returns',
  },
  maximum_drawdown: {
    available: true,
    reason: null,
    max_drawdown_pct: -40.4296,
    peak_date: '2026-01-16',
    peak_price: 1616.97,
    trough_date: '2026-07-01',
    trough_price: 963.23,
    recovery_date: null,
    recovery_status: 'not recovered within the period',
    drawdown_duration_days: 332,
    peak_to_trough_trading_days: 112,
    current_drawdown_pct: -26.45,
    downside_risk_level: 'high',
    price_basis: 'adjusted close',
  },
  financial_risks: [
    {
      id: 'increasing_debt',
      category: 'financial',
      name: 'Increasing debt',
      status: 'not_identified',
      severity: null,
      reason: 'Debt-to-equity is 0.10.',
      evidence: [],
    },
    {
      id: 'reduced_cash_flow',
      category: 'financial',
      name: 'Reduced cash flow',
      status: 'identified',
      severity: 'medium',
      reason: 'Operating cash flow fell year over year (FY ending 2026-03-31).',
      evidence: [
        {
          metric: 'operating_cash_flow',
          value: 1000,
          period: 'FY ending 2026-03-31',
          source: 'yfinance',
          retrieved_at: '2026-12-14T10:00:00Z',
          url: null,
        },
      ],
    },
    {
      id: 'weak_financial_stability',
      category: 'financial',
      name: 'Weak financial stability',
      status: 'cannot_confirm',
      severity: null,
      reason: 'Not enough financial data: current ratio not available.',
      evidence: [],
    },
  ],
  sector_risks: {
    sector: 'Technology',
    matched_profile: 'Information technology services',
    available: true,
    reason: null,
    items: [
      {
        id: 'sector_regulation',
        category: 'regulation changes',
        theme: 'Visa and data-protection rules.',
        status: 'supported_by_news',
        note: 'Supported by news.',
        articles: [
          {
            title: 'Regulator opens probe',
            url: 'https://example.com/probe',
            source_name: 'Example Wire',
            published_at: null,
            matched_on: 'regulatory_legal',
          },
        ],
      },
      {
        id: 'sector_competition',
        category: 'competition',
        theme: 'Price competition for contracts.',
        status: 'general_sector_consideration',
        note: 'General sector consideration, not company-specific evidence.',
        articles: [],
      },
    ],
  },
  conflicting_findings: [
    {
      id: 'trend_up_vs_profit_down',
      agents: ['technical', 'fundamental'],
      topic: 'Upward price trend while profitability is declining',
      finding_a: { agent: 'technical', statement: 'Price trend is upward.', metrics: {} },
      finding_b: { agent: 'fundamental', statement: 'Margins declined.', metrics: {} },
      type: 'divergent_signals',
      why_it_matters: 'Both should be read together.',
      evidence: [],
      note: 'Both findings are kept; neither is treated as correct.',
    },
  ],
  missing_or_outdated: [],
  scenarios: (['positive', 'negative', 'uncertain'] as const).map((kind) => ({
    title: `${kind} scenario`,
    kind,
    description: `Suppose the ${kind} drivers held.`,
    based_on: [],
    method: 'template' as const,
    drivers: [{ text: 'x', source_id: 'y', evidence: 'z' }],
    label: 'Hypothetical scenario, not a forecast.',
  })),
  uncertainty: {
    known: ['Annualised historical volatility 32.92% over 245 daily returns (source: yfinance).'],
    uncertain: ['Upward price trend while profitability is declining (divergent signals).'],
    missing: ['News Sentiment analysis unavailable: News analysis unavailable.'],
    limitations: ['Past prices do not guarantee future performance.'],
  },
  overall_risk: {
    level: 'moderate',
    score: 5,
    max_score: 10,
    score_breakdown: [
      { name: 'volatility', points: 2, max_points: 2, detail: 'volatility relatively high' },
      { name: 'maximum_drawdown', points: 2, max_points: 2, detail: 'historical downside risk high' },
      { name: 'financial_risks', points: 1, max_points: 4, detail: '1 identified' },
      { name: 'sector_risks', points: 0, max_points: 2, detail: '0 supported' },
    ],
    rule: 'high >= 6, moderate >= 3, otherwise low',
    summary: 'Overall historical risk level: moderate (5 of 10 points).',
    summary_method: 'template',
  },
}
