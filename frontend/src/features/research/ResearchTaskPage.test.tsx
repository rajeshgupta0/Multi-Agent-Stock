import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, vi } from 'vitest'

import type { ResearchTaskDetail } from '@/api/research'
import type { StageStatus } from '@/types/api'
import { json, mockFetch, tokens } from '@/test/mockFetch'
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

function stage(
  status: StageStatus,
  duration_ms: number | null = null,
  detail: string | null = null,
) {
  return { status, started_at: null, finished_at: null, duration_ms, detail }
}

function task(overrides: Partial<ResearchTaskDetail> = {}): ResearchTaskDetail {
  return {
    task_id: 't-1',
    status: 'running',
    analysis_period: '1Y',
    requested_agents: ['fundamental', 'technical', 'news', 'risk'],
    started_at: '2026-12-01T10:00:00Z',
    completed_at: null,
    error: null,
    created_at: '2026-12-01T10:00:00Z',
    security: SECURITY,
    progress: {
      seq: 3,
      stages: {
        data: stage('completed', 1200),
        fundamental: stage('running'),
        technical: stage('completed', 300),
        news_sentiment: stage('pending'),
        risk: stage('pending'),
        synthesis: stage('pending'),
      },
    },
    coverage: null,
    agent_outputs: {},
    supervisor_output: null,
    data_snapshot_ids: {},
    agent_runs: [],
    ...overrides,
  } as ResearchTaskDetail
}

const COMPLETED = task({
  status: 'partial',
  completed_at: '2026-12-01T10:01:00Z',
  error: 'Agents not available: news_sentiment (timed out after 120 s)',
  coverage: {
    succeeded: ['fundamental', 'technical', 'risk'],
    failed: ['news_sentiment'],
    ratio: 0.75,
  },
  progress: {
    seq: 9,
    stages: {
      data: stage('completed', 1200),
      fundamental: stage('completed', 800),
      technical: stage('completed', 300),
      news_sentiment: stage('timeout', 120000, 'timed out after 120 s'),
      risk: stage('partial', 90),
      synthesis: stage('completed', 5),
    },
  },
  supervisor_output: {
    company_name: 'Infosys Limited',
    executive_summary:
      'Return on equity was 21.5%. These findings describe past data and are not predictions or advice.',
    summary_method: 'template',
    generated_at: '2026-12-01T10:01:00Z',
    disclaimer: 'For research and educational purposes only. Not investment advice.',
    warnings: [],
    coverage: {
      agents: [
        {
          agent: 'fundamental',
          requested: true,
          status: 'completed',
          error: null,
          duration_ms: 800,
        },
        {
          agent: 'news_sentiment',
          requested: true,
          status: 'timeout',
          error: 'timed out after 120 s',
          duration_ms: null,
        },
      ],
      succeeded: ['fundamental', 'technical', 'risk'],
      failed: ['news_sentiment'],
      ratio: 0.75,
    },
    themes: [
      {
        theme: 'financial_health',
        label: 'Financial Health',
        available: true,
        reason: null,
        findings: [
          {
            id: 'fundamental:roe',
            theme: 'financial_health',
            title: 'Return on equity was 21.5%',
            detail: 'ROE = 21.5%.',
            direction: 'positive',
            confidence: 'high',
            agents: ['fundamental'],
            merged_ids: ['fundamental:roe'],
            evidence: [
              { agent: 'fundamental', ref: 'roe', kind: 'metric', value: 21.5, unit: '%' },
              {
                agent: 'fundamental',
                ref: 'https://fixture.test/INFY',
                kind: 'url',
                value: null,
                unit: null,
              },
            ],
          },
        ],
      },
      {
        theme: 'news_events',
        label: 'News & Events',
        available: false,
        reason: 'news sentiment agent timeout: timed out after 120 s',
        findings: [],
      },
    ],
    cross_agent_conflicts: [
      {
        rule_id: 'trend_up_vs_profit_down',
        title: 'Trend vs profit',
        finding_a: { agent: 'technical', statement: 'Price trend is upward', metrics: {} },
        finding_b: { agent: 'fundamental', statement: 'Net income declined', metrics: {} },
        note: '',
      },
    ],
    news_conflicts: [],
  },
})

/** Minimal EventSource stand-in: tests push named events into the latest instance. */
class FakeEventSource {
  static last: FakeEventSource | null = null
  closed = false
  onerror: (() => void) | null = null
  private listeners = new Map<string, ((e: MessageEvent<string>) => void)[]>()
  constructor(public url: string) {
    FakeEventSource.last = this
  }
  addEventListener(type: string, fn: (e: MessageEvent<string>) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn])
  }
  emit(type: string, data: unknown) {
    if (this.closed) return // a closed stream delivers nothing, like the real one
    for (const fn of this.listeners.get(type) ?? []) {
      fn(new MessageEvent(type, { data: JSON.stringify(data) }))
    }
  }
  close() {
    this.closed = true
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  FakeEventSource.last = null
})

describe('research run page', () => {
  it('loads the full results when the stream reports a terminal status', async () => {
    // Regression: the final `progress` event flips the status to completed, which closed
    // the stream before `done` arrived, so the page said "Completed" with no results.
    vi.stubGlobal('EventSource', FakeEventSource)
    let detailCalls = 0
    mockFetch({
      ...signedIn,
      'GET /research/t-1': () => json(++detailCalls === 1 ? task() : COMPLETED),
      'POST /research/t-1/events-token': json({ token: 'evt', expires_in: 60 }),
    })
    renderRoute('/research/t-1')
    await screen.findByRole('navigation', { name: 'Research progress' })
    const source = await vi.waitFor(() => {
      if (!FakeEventSource.last) throw new Error('no EventSource yet')
      return FakeEventSource.last
    })
    expect(source.url).toContain('/research/t-1/events?token=evt')

    source.emit('progress', { status: COMPLETED.status, progress: COMPLETED.progress })
    // Let React re-render with the terminal status (and run effect cleanups) before `done`.
    expect(await screen.findByText(/^(Completed|Partial)$/)).toBeInTheDocument()
    source.emit('done', {})
    expect(await screen.findByTestId('executive-summary')).toHaveTextContent('21.5%')
    expect(source.closed).toBe(true)
  })

  it('shows the live progress stepper with per-agent status and duration', async () => {
    mockFetch({ ...signedIn, 'GET /research/t-1': json(task()) })
    renderRoute('/research/t-1')
    const progress = await screen.findByRole('navigation', { name: 'Research progress' })
    expect(within(progress).getByTestId('stage-data')).toHaveTextContent('Done · 1.2 s')
    expect(within(progress).getByTestId('stage-fundamental')).toHaveTextContent('Running…')
    expect(within(progress).getByTestId('stage-technical')).toHaveTextContent('Done · 300 ms')
    expect(within(progress).getByTestId('stage-synthesis')).toHaveTextContent('Waiting')
    expect(screen.getByRole('list', { name: 'Run in parallel' })).toBeInTheDocument()
    expect(screen.queryByTestId('executive-summary')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Re-run' })).toBeDisabled()
  })

  it('shows results: summary, coverage, themed findings with evidence, conflicts', async () => {
    mockFetch({ ...signedIn, 'GET /research/t-1': json(COMPLETED) })
    renderRoute('/research/t-1')
    expect(await screen.findByTestId('executive-summary')).toHaveTextContent('21.5%')
    expect(screen.getByTestId('stage-news_sentiment')).toHaveTextContent('Timed out')
    expect(screen.getByText('3 of 4 agents')).toBeInTheDocument()

    const finding = screen.getByTestId('themed-finding')
    expect(within(finding).getByRole('link', { name: 'roe: 21.5 %' })).toHaveAttribute(
      'href',
      '/stock/NSE/INFY?tab=fundamentals',
    )
    const source = within(finding).getByRole('link', { name: 'Source (fixture.test)' })
    expect(source).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByText(/Not available: news sentiment agent timeout/)).toBeInTheDocument()

    const conflicts = screen.getByTestId('cross-conflicts')
    expect(
      within(conflicts)
        .getAllByRole('columnheader')
        .map((h) => h.textContent),
    ).toEqual(['Finding A (agent)', 'Finding B (agent)'])
    expect(
      within(screen.getByTestId('coverage')).getByRole('link', { name: 'News & Sentiment' }),
    ).toHaveAttribute('href', '/stock/NSE/INFY?tab=news')
    expect(
      screen.getAllByRole('note').some((n) => n.textContent?.includes('Not investment advice.')),
    ).toBe(true)
    expect(screen.getByRole('link', { name: 'Open report' })).toHaveAttribute(
      'href',
      '/reports?task=t-1',
    )
  })

  it('re-runs a finished task and opens the new one', async () => {
    const { calls } = mockFetch({
      ...signedIn,
      'GET /research/t-1': json(COMPLETED),
      'POST /research/t-1/rerun': json({
        task_id: 't-2',
        status: 'queued',
        existing: false,
        events_url: '',
        task_url: '',
      }),
      'GET /research/t-2': json(task({ task_id: 't-2', rerun_of: 't-1' })),
    })
    renderRoute('/research/t-1')
    await screen.findByTestId('executive-summary')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Re-run' }))
    expect(await screen.findByRole('link', { name: 'an earlier task' })).toHaveAttribute(
      'href',
      '/research/t-1',
    )
    expect(calls.some((c) => c.path === '/research/t-1/rerun')).toBe(true)
  })
})

describe('start full research', () => {
  it('starts a run from the stock page and navigates to it', async () => {
    const { calls } = mockFetch({
      ...signedIn,
      'GET /securities/NSE/INFY': json(SECURITY),
      'POST /research': json({
        task_id: 't-9',
        status: 'queued',
        existing: false,
        events_url: '',
        task_url: '',
      }),
      'GET /research/t-9': json(task({ task_id: 't-9', status: 'queued' })),
    })
    renderRoute('/stock/NSE/INFY')
    await userEvent
      .setup()
      .click(await screen.findByRole('button', { name: 'Start full research' }))
    expect(await screen.findByRole('heading', { name: 'INFY research' })).toBeInTheDocument()
    const post = calls.find((c) => c.path === '/research' && c.init?.method === 'POST')
    expect(post?.init?.body).toBe(JSON.stringify({ exchange: 'NSE', symbol: 'INFY', period: '1Y' }))
  })
})
