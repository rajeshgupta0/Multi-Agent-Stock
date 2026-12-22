import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, vi } from 'vitest'

import type { ReportSummary, ResearchTaskDetail } from '@/api/research'
import type { AgentStatusInfo, TaskStatus } from '@/types/api'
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

function agent(
  name: AgentStatusInfo['name'],
  status: AgentStatusInfo['status'],
  over: Partial<AgentStatusInfo> = {},
): AgentStatusInfo {
  return {
    name,
    status,
    retry_count: 0,
    max_attempts: 3,
    last_error_kind: null,
    last_error_message: null,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    detail: null,
    ...over,
  }
}

function live(over: Partial<TaskStatus> = {}): TaskStatus {
  return {
    task_id: 't-1',
    overall_status: 'running',
    current_step: 'understand_request',
    agents: [
      agent('fundamental', 'completed', { duration_ms: 1200 }),
      agent('technical', 'completed', { duration_ms: 300 }),
      agent('news', 'running'),
      agent('risk', 'pending'),
    ],
    warnings: [],
    report: { status: 'pending', detail: null },
    error: null,
    updated_at: '2026-12-01T10:00:05Z',
    ...over,
  }
}

const TIMED_OUT = { last_error_kind: 'transient', last_error_message: 'provider timeout' }
const PARTIAL = live({
  overall_status: 'partial',
  current_step: null,
  report: { status: 'partial', detail: null },
  agents: [
    agent('fundamental', 'completed', { duration_ms: 1200 }),
    agent('technical', 'completed', { duration_ms: 300 }),
    agent('news', 'unavailable', { ...TIMED_OUT, retry_count: 2 }),
    agent('risk', 'completed', { duration_ms: 90, detail: 'news: unavailable' }),
  ],
  warnings: ['News analysis unavailable after 3 attempts: provider timeout'],
})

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
    coverage: null,
    agent_outputs: {},
    supervisor_output: null,
    data_snapshot_ids: {},
    agent_runs: [],
    ...overrides,
  } as ResearchTaskDetail
}

const COMPLETED = task({
  report: {
    report_id: 'r-1',
    version: 1,
    status: 'partial',
    generated_at: '2026-12-01T10:01:00Z',
    error: null,
  },
  status: 'partial',
  completed_at: '2026-12-01T10:01:00Z',
  error: 'Agents not available: news_sentiment (timed out after 120 s)',
  coverage: {
    succeeded: ['fundamental', 'technical', 'risk'],
    failed: ['news_sentiment'],
    ratio: 0.75,
  },
})

const SUMMARY: ReportSummary = {
  company: 'Infosys Limited',
  executive_summary:
    'Return on equity was 21.5%. These findings describe past data and are not predictions or advice.',
  summary_method: 'template',
  generated_at: '2026-12-01T10:01:00Z',
  disclaimer: 'For research and educational purposes only. Not investment advice.',
  warnings: ['News analysis unavailable after 3 attempts: timed out'],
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
        status: 'unavailable',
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
      reason: 'timed out after 120 s',
      findings: [],
    },
  ],
  conflicts: [
    {
      id: 'trend_vs_profitability',
      agents: ['technical', 'fundamental'],
      topic: 'trend_vs_profitability',
      finding_a: { agent: 'technical', statement: 'Price trend is upward', evidence: [] },
      finding_b: { agent: 'fundamental', statement: 'Net income declined', evidence: [] },
      other_findings: [],
      type: 'divergent_signals',
      needs_attention_because: 'They describe different things.',
      severity: 'medium',
    },
  ],
}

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
  it('keeps every section of the run in tabs, with the reason for a missing one', async () => {
    const { calls } = mockFetch({
      ...signedIn,
      'GET /research/t-1': json({
        ...COMPLETED,
        supervisor_output: {
          overall_status: 'partial',
          reason: null,
          warnings: [],
          unavailable_sections: [{ agent: 'news', reason: 'provider timeout' }],
        },
      }),
      'GET /research/t-1/status': json(PARTIAL),
      'GET /research/t-1/summary': json(SUMMARY),
    })
    renderRoute('/research/t-1')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'News' }))
    expect(screen.getByTestId('section-unavailable')).toHaveTextContent(
      'Not available provider timeout',
    )
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'Summary',
      'Fundamentals',
      'Technical',
      'News',
      'Risk',
      'Report',
    ])
    // the page shows what was stored; it never runs an agent itself
    expect(calls.some((c) => c.path.startsWith('/agents'))).toBe(false)
  })

  it('offers to regenerate a failed report and keeps the results', async () => {
    const { calls } = mockFetch({
      ...signedIn,
      'GET /research/t-1': json({
        ...COMPLETED,
        report: { ...COMPLETED.report, status: 'failed', error: 'disk full' },
      }),
      'GET /research/t-1/status': json({
        ...PARTIAL,
        report: { status: 'failed', detail: 'disk full' },
      }),
      'GET /research/t-1/summary': json(SUMMARY),
      'POST /research/t-1/report/regenerate': json({ report_id: 'r-2', version: 2 }, 201),
    })
    renderRoute('/research/t-1?tab=report')
    expect(await screen.findByTestId('missing-report')).toHaveTextContent(
      'The report could not be generated: disk full. The analysis results are kept.',
    )
    expect(await screen.findByTestId('report-status')).toHaveTextContent('ReportFaileddisk full')
    expect(screen.queryByRole('link', { name: 'Open report' })).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Regenerate report' }))
    await vi.waitFor(() =>
      expect(calls.some((c) => c.path === '/research/t-1/report/regenerate')).toBe(true),
    )
  })

  it('follows the stream and loads the full results when it reports a final status', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    let detailCalls = 0
    mockFetch({
      ...signedIn,
      'GET /research/t-1/summary': json(SUMMARY),
      'GET /research/t-1/status': json(live()),
      'GET /research/t-1': () => json(++detailCalls === 1 ? task() : COMPLETED),
      'POST /research/t-1/events-token': json({ token: 'evt', expires_in: 60 }),
    })
    renderRoute('/research/t-1')
    const source = await vi.waitFor(
      () => {
        if (!FakeEventSource.last) throw new Error('no EventSource yet')
        return FakeEventSource.last
      },
      { timeout: 5000 }, // three requests come first; the default 1 s is short on a busy machine
    )
    expect(source.url).toContain('/research/t-1/events?token=evt')

    source.emit('status', live({ current_step: 'risk_analysis', agents: PARTIAL.agents }))
    expect(await screen.findByText('Analysing risk…')).toBeInTheDocument()
    source.emit('status', PARTIAL)
    source.emit('done', { overall_status: 'partial' })
    expect(await screen.findByTestId('executive-summary')).toHaveTextContent('21.5%')
    expect(source.closed).toBe(true)
  }, 10_000)

  it('polls /status when the stream fails, and stops once the run is final', async () => {
    let statusCalls = 0
    const { calls } = mockFetch({
      ...signedIn, // no events-token route: the stream cannot open
      'GET /research/t-1': () => json(statusCalls > 1 ? COMPLETED : task()),
      'GET /research/t-1/status': () => json(++statusCalls > 1 ? PARTIAL : live()),
      'GET /research/t-1/summary': json(SUMMARY),
    })
    renderRoute('/research/t-1')
    expect(
      await screen.findByTestId('executive-summary', {}, { timeout: 4000 }),
    ).toBeInTheDocument()
    await new Promise((resolve) => setTimeout(resolve, 2300))
    expect(calls.filter((c) => c.path === '/research/t-1/status')).toHaveLength(2)
  }, 10_000)

  it('shows one row per agent with its status', async () => {
    mockFetch({
      ...signedIn,
      'GET /research/t-1': json(task()),
      'GET /research/t-1/status': json(live()),
    })
    renderRoute('/research/t-1')
    expect(await screen.findByTestId('agent-fundamental')).toHaveTextContent(
      'Fundamental AnalysisCompleted1.2 s',
    )
    expect(screen.getByTestId('agent-technical')).toHaveTextContent('Completed300 ms')
    expect(screen.getByTestId('agent-news')).toHaveTextContent('News AnalysisRunning')
    expect(screen.getByTestId('agent-risk')).toHaveTextContent('Risk AnalysisPending')
    expect(screen.queryByTestId('status-banner')).not.toBeInTheDocument()
    expect(screen.queryByTestId('executive-summary')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Re-run' })).toBeDisabled()
  })

  it('shows results: summary, coverage, themed findings with evidence, conflicts', async () => {
    mockFetch({
      ...signedIn,
      'GET /research/t-1': json(COMPLETED),
      'GET /research/t-1/status': json(PARTIAL),
      'GET /research/t-1/summary': json(SUMMARY),
    })
    renderRoute('/research/t-1')
    expect(await screen.findByTestId('executive-summary')).toHaveTextContent('21.5%')
    expect(screen.getByTestId('status-banner')).toHaveTextContent(
      'Partial. News Analysis unavailable: provider timeout after 3 attempts. Other results are shown.',
    )
    expect(screen.getByTestId('agent-news')).toHaveTextContent('Unavailableprovider timeout')
    // finished, but with gaps: the row says so
    expect(screen.getByTestId('agent-risk')).toHaveTextContent('Some data was missing')
    expect(screen.getByText('3 of 4 agents')).toBeInTheDocument()

    const finding = screen.getByTestId('themed-finding')
    expect(within(finding).getByRole('link', { name: 'roe: 21.5 %' })).toHaveAttribute(
      'href',
      '/stock/NSE/INFY?tab=fundamentals',
    )
    const source = within(finding).getByRole('link', { name: 'Source (fixture.test)' })
    expect(source).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByTestId('unavailable')).toHaveTextContent(
      'Not availabletimed out after 120 s',
    )

    // both findings are shown side by side, with a type and no winner
    const conflicts = screen.getByTestId('conflicts')
    expect(within(conflicts).getByText('Divergent signals')).toBeInTheDocument()
    expect(conflicts).toHaveTextContent('Why it needs attention: They describe different things.')
    expect(conflicts).toHaveTextContent('Price trend is upward (Technical)')
    expect(conflicts).toHaveTextContent('Net income declined (Fundamental)')
    expect(screen.getByTestId('run-warnings')).toHaveTextContent('unavailable after 3 attempts')
    expect(
      within(screen.getByTestId('coverage')).getByRole('link', { name: 'News & Sentiment' }),
    ).toHaveAttribute('href', '/stock/NSE/INFY?tab=news')
    expect(
      screen.getAllByRole('note').some((n) => n.textContent?.includes('Not investment advice.')),
    ).toBe(true)
    expect(screen.getByRole('link', { name: 'Open report' })).toHaveAttribute(
      'href',
      '/reports/r-1',
    )
  })

  it('shows retries, failed attempts and skipped agents', async () => {
    mockFetch({
      ...signedIn,
      'GET /research/t-1': json(task()),
      'GET /research/t-1/status': json(
        live({
          agents: [
            agent('fundamental', 'skipped'),
            agent('technical', 'failed', TIMED_OUT),
            agent('news', 'retrying', { ...TIMED_OUT, retry_count: 1 }),
            agent('risk', 'pending'),
          ],
        }),
      ),
    })
    renderRoute('/research/t-1')
    const news = await screen.findByTestId('agent-news')
    expect(news).toHaveTextContent('Retrying, attempt 2 of 3')
    expect(news).toHaveTextContent('Previous attempt: provider timeout')
    expect(screen.getByTestId('agent-technical')).toHaveTextContent('Failedprovider timeout')
    expect(screen.getByTestId('agent-fundamental')).toHaveTextContent('Skippednot requested')
  })

  it('shows only the reason when the whole run failed', async () => {
    const error = 'No agent produced results'
    const { calls } = mockFetch({
      ...signedIn,
      'GET /research/t-1': json(task({ status: 'failed', error })),
      'GET /research/t-1/status': json(
        live({ overall_status: 'failed', current_step: null, error }),
      ),
    })
    renderRoute('/research/t-1')
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed. No agent produced results')
    expect(screen.queryByRole('link', { name: 'Open report' })).not.toBeInTheDocument()
    expect(calls.some((c) => c.path.endsWith('/summary'))).toBe(false)
  })

  it('re-runs a finished task and opens the new one', async () => {
    const { calls } = mockFetch({
      ...signedIn,
      'GET /research/t-1': json(COMPLETED),
      'GET /research/t-1/status': json(PARTIAL),
      'GET /research/t-1/summary': json(SUMMARY),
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
    // one request only: the page never calls an agent itself
    const posts = calls.filter((c) => c.method === 'POST' && !c.path.startsWith('/auth'))
    expect(posts.map((c) => c.path)).toEqual(['/research'])
    const [post] = posts
    expect(post?.init?.body).toBe(
      JSON.stringify({ ticker: 'INFY', market: 'NSE', analysis_period: '1Y' }),
    )
  })
})
