import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, vi } from 'vitest'

import type { NewsArticleOut, NewsSentimentOutput } from '@/api/agents'
import { json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

import { applyFilters, DEFAULT_FILTERS } from './filters'

vi.mock('./NewsCharts', () => ({
  default: () => <div data-testid="news-charts" />,
}))

beforeEach(() => resetStores())

const DISCLAIMER = 'For research and educational purposes only. Not investment advice.'

function article(id: string, overrides: Partial<NewsArticleOut> = {}): NewsArticleOut {
  return {
    id,
    headline: `Headline ${id}`,
    summary: `Summary ${id}`,
    summary_method: 'llm',
    url: `https://news.example.com/${id}`,
    source_name: 'Example News',
    source_type: 'news',
    provider: 'newsapi',
    published_at: '2026-12-01T09:00:00Z',
    retrieved_at: '2026-12-02T10:00:00Z',
    sentiment: 'neutral',
    confidence: 'medium',
    method: 'llm',
    rationale: `Rationale ${id}`,
    finbert: null,
    llm_label: 'neutral',
    llm_confidence: 'medium',
    events: ['other'],
    entities: { counterparty: null, deal_value: null, dates: [] },
    flags: [],
    cluster_id: null,
    from_cache: false,
    ...overrides,
  }
}

const ARTICLES = [
  article('a1', {
    headline: 'Infosys wins large contract from European bank',
    sentiment: 'positive',
    confidence: 'high',
    events: ['partnership_contract'],
    cluster_id: 'c1',
  }),
  article('a2', {
    headline: 'Infosys contract valued at $1.5 billion, report says',
    sentiment: 'positive',
    events: ['partnership_contract'],
    cluster_id: 'c1',
    source_name: 'Other Wire',
    flags: ['model_disagreement'],
  }),
  article('a3', {
    headline: 'Infosys faces regulatory probe',
    sentiment: 'negative',
    events: ['regulatory_legal'],
    source_type: 'regulatory_filing',
    published_at: '2026-11-20T09:00:00Z',
  }),
]

function output(overrides: Partial<NewsSentimentOutput> = {}): NewsSentimentOutput {
  return {
    agent_name: 'news_sentiment',
    agent_version: '1.0.0',
    security: { symbol: 'INFY', exchange: 'NSE', currency: 'INR' },
    analysis_period: '1M',
    generated_at: '2026-12-02T10:00:00Z',
    inputs_summary: {},
    metrics: [],
    findings: [],
    summary_text: 'Coverage over the last 30 days was mostly positive.',
    data_gaps: [],
    warnings: [],
    provenance: [],
    status: 'completed',
    llm_used: true,
    duration_ms: 50,
    error: null,
    disclaimer: DISCLAIMER,
    articles: ARTICLES,
    corporate_events: [
      {
        cluster_id: 'c1',
        event_type: 'partnership_contract',
        title: 'Infosys wins large contract from European bank',
        earliest_published_at: '2026-12-01T09:00:00Z',
        sources: [
          {
            article_id: 'a1',
            source_name: 'Example News',
            source_type: 'news',
            url: 'https://news.example.com/a1',
            published_at: '2026-12-01T09:00:00Z',
          },
          {
            article_id: 'a2',
            source_name: 'Other Wire',
            source_type: 'news',
            url: 'https://news.example.com/a2',
            published_at: '2026-12-01T10:00:00Z',
          },
        ],
        official_confirmed: false,
        confirmation: 'Reported by media only',
        verification: 'unverified',
        unverified_reasons: ['sources disagree on deal_value'],
        has_conflicts: true,
        sentiment: 'positive',
      },
    ],
    conflicts: [
      {
        cluster_id: 'c1',
        event_title: 'Infosys wins large contract from European bank',
        field: 'deal_value',
        values_by_source: [
          { source: 'Example News', url: 'https://news.example.com/a1', value: '$1.2 billion' },
          { source: 'Other Wire', url: 'https://news.example.com/a2', value: '$1.5 billion' },
        ],
        method: 'rule',
      },
    ],
    aggregate: {
      article_count: 3,
      scored_count: 3,
      counts: { positive: 2, negative: 1, neutral: 0, unavailable: 0 },
      shares: { positive: 0.667, negative: 0.333, neutral: 0 },
      recency_weighted_score: 0.42,
      half_life_days: 7,
      score_explanation: 'Recency-weighted mean of +1/0/−1 labels, half-life 7 days.',
    },
    timeline: [],
    window_days: 30,
    news_available: true,
    news_reason: null,
    methods: { finbert: 'ProsusAI/finbert', llm: 'claude-opus-5-5' },
    ...overrides,
  }
}

function routes(result: NewsSentimentOutput) {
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
    'POST /agents/news/run': json(result),
  }
}

describe('applyFilters', () => {
  it('filters by sentiment, event, source type, date range and headline search', () => {
    expect(
      applyFilters(ARTICLES, { ...DEFAULT_FILTERS, sentiment: 'negative' }).map((a) => a.id),
    ).toEqual(['a3'])
    expect(
      applyFilters(ARTICLES, { ...DEFAULT_FILTERS, eventType: 'partnership_contract' }).map(
        (a) => a.id,
      ),
    ).toEqual(['a1', 'a2'])
    expect(
      applyFilters(ARTICLES, { ...DEFAULT_FILTERS, sourceType: 'regulatory_filing' }).map(
        (a) => a.id,
      ),
    ).toEqual(['a3'])
    expect(
      applyFilters(ARTICLES, { ...DEFAULT_FILTERS, from: '2026-11-25' }).map((a) => a.id),
    ).toEqual(['a1', 'a2'])
    expect(
      applyFilters(ARTICLES, { ...DEFAULT_FILTERS, to: '2026-11-25' }).map((a) => a.id),
    ).toEqual(['a3'])
    expect(
      applyFilters(ARTICLES, { ...DEFAULT_FILTERS, search: 'VALUED' }).map((a) => a.id),
    ).toEqual(['a2'])
  })
})

describe('news tab', () => {
  it('runs the agent and renders events, articles, conflicts and the disclaimer', async () => {
    const { calls } = mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=news')

    expect(await screen.findByTestId('news-charts')).toBeInTheDocument()
    const run = calls.find((c) => c.path === '/agents/news/run')
    expect(run?.init?.body).toBe(JSON.stringify({ exchange: 'NSE', symbol: 'INFY', days: 30 }))

    expect(screen.getByTestId('score-explanation')).toHaveTextContent('half-life 7 days')

    const articles = screen.getAllByTestId('article')
    expect(articles).toHaveLength(3)
    const link = within(articles[0] as HTMLElement).getByRole('link', {
      name: 'Infosys wins large contract from European bank',
    })
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(articles[0]).toHaveTextContent('Positive · high confidence')
    expect(articles[0]).toHaveTextContent('Retrieved')
    expect(articles[1]).toHaveTextContent('Model disagreement')

    const card = screen.getByTestId('event-card')
    expect(card).toHaveTextContent('Media only')
    expect(card).toHaveTextContent('Conflicting reports')
    expect(card).toHaveTextContent('Could not be verified')
    const user = userEvent.setup()
    await user.click(within(card).getByRole('button', { name: 'Show 2 sources' }))
    expect(within(card).getByRole('link', { name: 'Other Wire' })).toHaveAttribute(
      'rel',
      'noopener noreferrer',
    )

    expect(
      within(screen.getByRole('region', { name: 'Summary' })).getByRole('note'),
    ).toHaveTextContent(DISCLAIMER)
  })

  it('shows each conflict as a table of values by source', async () => {
    mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=news')
    const table = await screen.findByTestId('conflict-table')
    expect(table).toHaveTextContent('Deal value')
    const rows = within(table).getAllByRole('row')
    expect(rows).toHaveLength(3)
    expect(rows[1]).toHaveTextContent('Example News')
    expect(rows[1]).toHaveTextContent('$1.2 billion')
    expect(rows[2]).toHaveTextContent('Other Wire')
    expect(rows[2]).toHaveTextContent('$1.5 billion')
  })

  it('applies UI filters to the article list', async () => {
    mockFetch(routes(output()))
    renderRoute('/stock/NSE/INFY?tab=news')
    await screen.findByTestId('news-charts')
    const user = userEvent.setup()

    await user.selectOptions(screen.getByLabelText('Sentiment'), 'negative')
    expect(screen.getAllByTestId('article')).toHaveLength(1)
    expect(screen.getByText('Infosys faces regulatory probe')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Clear filters' }))
    await user.type(screen.getByLabelText('Search headlines'), 'nothing-matches')
    expect(screen.queryAllByTestId('article')).toHaveLength(0)
    expect(screen.getByText('No articles match the filters.')).toBeInTheDocument()
  })

  it('shows "News source not configured" when no source is set up', async () => {
    mockFetch(
      routes(
        output({
          articles: [],
          corporate_events: [],
          conflicts: [],
          aggregate: null,
          news_available: false,
          news_reason: 'no news source is configured (set NEWSAPI_KEY or FINNHUB_KEY)',
          status: 'partial',
        }),
      ),
    )
    renderRoute('/stock/NSE/INFY?tab=news')
    expect(await screen.findByTestId('news-empty')).toHaveTextContent('News source not configured')
  })

  it('shows "No relevant news" when the window has no articles', async () => {
    mockFetch(
      routes(
        output({
          articles: [],
          corporate_events: [],
          conflicts: [],
          aggregate: null,
          news_available: false,
          news_reason: 'no relevant articles in the window',
        }),
      ),
    )
    renderRoute('/stock/NSE/INFY?tab=news')
    expect(await screen.findByTestId('news-empty')).toHaveTextContent(
      'No relevant news in the last 30 days',
    )
  })
})
