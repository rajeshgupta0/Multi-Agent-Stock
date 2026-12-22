import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach } from 'vitest'

import { StarButton } from '@/features/watchlist/StarButton'
import { apiError, json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

beforeEach(() => resetStores())

const SECURITY = {
  security_id: 's-1',
  symbol: 'INFY',
  exchange: 'NSE',
  name: 'Infosys Limited',
  currency: 'INR',
}

const signedIn = { 'POST /auth/refresh': json(tokens()) }

describe('watchlist page', () => {
  it('shows an empty state', async () => {
    mockFetch({ ...signedIn, 'GET /watchlist': json({ items: [] }) })
    renderRoute('/watchlist')
    expect(await screen.findByText('Your watchlist is empty.')).toBeInTheDocument()
  })

  it('lists items with "Not available" price and removes them', async () => {
    let items = [{ id: 'w-1', note: 'Q3', added_at: '2026-12-01T10:00:00Z', security: SECURITY }]
    mockFetch({
      ...signedIn,
      'GET /watchlist': () => json({ items }),
      'DELETE /watchlist/w-1': () => {
        items = []
        return new Response(null, { status: 204 })
      },
    })
    renderRoute('/watchlist')
    const row = (await screen.findByRole('rowheader', { name: 'INFY' })).closest('tr')
    if (!row) throw new Error('watchlist row not rendered')
    expect(within(row).getByText('Infosys Limited')).toBeInTheDocument()
    expect(within(row).getByText('INR')).toBeInTheDocument()
    expect(within(row).getByText('Not available')).toBeInTheDocument()
    expect(within(row).getByText('Q3')).toBeInTheDocument()

    await userEvent.setup().click(within(row).getByRole('button', { name: /Remove INFY/ }))
    expect(await screen.findByText('Your watchlist is empty.')).toBeInTheDocument()
  })
})

describe('watchlist star button', () => {
  it('adds and removes a company', async () => {
    let items: unknown[] = []
    const { calls } = mockFetch({
      'GET /watchlist': () => json({ items }),
      'POST /watchlist': () => {
        items = [{ id: 'w-1', note: null, added_at: '2026-12-01T10:00:00Z', security: SECURITY }]
        return json(items[0], 201)
      },
      'DELETE /watchlist/w-1': () => {
        items = []
        return new Response(null, { status: 204 })
      },
    })
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={queryClient}>
        <StarButton securityId="s-1" symbol="INFY" exchange="NSE" />
      </QueryClientProvider>,
    )
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Add INFY (NSE) to watchlist' }))
    const remove = await screen.findByRole('button', { name: 'Remove INFY (NSE) from watchlist' })
    expect(remove).toHaveAttribute('aria-pressed', 'true')
    const post = calls.find((c) => c.method === 'POST' && c.path === '/watchlist')
    expect(post?.init?.body).toBe(JSON.stringify({ security_id: 's-1' }))
    await user.click(remove)
    expect(
      await screen.findByRole('button', { name: 'Add INFY (NSE) to watchlist' }),
    ).toHaveAttribute('aria-pressed', 'false')
  })
})

describe('research history page', () => {
  it('lists tasks with status chips and filters by symbol', async () => {
    const task = {
      task_id: 't-1',
      status: 'partial',
      analysis_period: '1Y',
      requested_agents: ['fundamental'],
      started_at: null,
      completed_at: null,
      error: null,
      created_at: '2026-12-01T10:00:00Z',
      security: SECURITY,
      coverage: { succeeded: ['fundamental'], failed: ['news_sentiment'], ratio: 0.5 },
      agent_status: {
        fundamental: 'completed',
        technical: 'skipped',
        news: 'unavailable',
        risk: 'skipped',
      },
    }
    const { calls } = mockFetch({
      'POST /research/t-1/rerun': json({
        task_id: 't-2',
        status: 'queued',
        existing: false,
        events_url: '',
        task_url: '',
      }),
      'GET /research/t-2': json({
        ...task,
        task_id: 't-2',
        status: 'queued',
        agent_outputs: {},
        supervisor_output: null,
        data_snapshot_ids: {},
        agent_runs: [],
      }),
      ...signedIn,
      'GET /research': (_init, url) => {
        const symbol = new URL(url).searchParams.get('symbol')
        const items = !symbol || symbol === 'INFY' ? [task] : []
        return json({ items, page: 1, size: 20, total: items.length })
      },
    })
    renderRoute('/research')
    const link = await screen.findByRole('link', { name: /INFY/ })
    expect(link).toHaveAttribute('href', '/research/t-1')
    expect(link).toHaveTextContent('Period 1Y')
    const item = screen.getByTestId('history-item')
    expect(within(item).getByText('Partial')).toBeInTheDocument()
    expect(item).toHaveTextContent('Coverage 1/2')
    expect(within(item).getByText('News Analysis: Unavailable')).toBeInTheDocument()
    expect(within(item).getByText('Technical Analysis: Skipped')).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(within(item).getByRole('button', { name: 'Re-run research for INFY' }))
    expect(await screen.findByRole('heading', { name: 'INFY research' })).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/research/t-1/rerun')).toBe(true)
  })

  it('filters history by symbol', async () => {
    const task = {
      task_id: 't-1',
      status: 'completed',
      analysis_period: '1Y',
      requested_agents: ['fundamental'],
      started_at: null,
      completed_at: null,
      error: null,
      created_at: '2026-12-01T10:00:00Z',
      security: SECURITY,
    }
    const { calls } = mockFetch({
      ...signedIn,
      'GET /research': (_init, url) => {
        const symbol = new URL(url).searchParams.get('symbol')
        const items = !symbol || symbol === 'INFY' ? [task] : []
        return json({ items, page: 1, size: 20, total: items.length })
      },
    })
    renderRoute('/research')
    await screen.findByRole('link', { name: /INFY/ })

    await userEvent.setup().type(screen.getByLabelText('Filter by symbol'), 'tcs')
    expect(await screen.findByText('No research found for TCS.')).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/research')).toBe(true)
  })
})

describe('preferences page', () => {
  const prefs = {
    preferred_markets: ['NSE', 'BSE'],
    default_exchange: null,
    analysis_period: '1Y',
    price_interval: '1d',
    theme: null,
    updated_at: '2026-12-01T10:00:00Z',
  }

  it('updates optimistically and saves', async () => {
    let resolvePut: (r: Response) => void = () => {}
    mockFetch({
      ...signedIn,
      'GET /preferences': json(prefs),
      'PUT /preferences': (init) =>
        new Promise<Response>((resolve) => {
          resolvePut = resolve
          void init
        }),
    })
    renderRoute('/settings/preferences')
    const nyse = await screen.findByRole('checkbox', { name: 'NYSE' })
    await userEvent.setup().click(nyse)
    // Checked immediately, before the server answers.
    expect(nyse).toBeChecked()
    expect(screen.getByText('Saving…')).toBeInTheDocument()
    resolvePut(json({ ...prefs, preferred_markets: ['NSE', 'BSE', 'NYSE'] }))
    await waitFor(() => expect(screen.queryByText('Saving…')).not.toBeInTheDocument())
    expect(nyse).toBeChecked()
  })

  it('rolls back when the server rejects the change', async () => {
    mockFetch({
      ...signedIn,
      'GET /preferences': json(prefs),
      'PUT /preferences': apiError(422, 'VALIDATION_ERROR', 'Request validation failed'),
    })
    renderRoute('/settings/preferences')
    const nyse = await screen.findByRole('checkbox', { name: 'NYSE' })
    await userEvent.setup().click(nyse)
    await waitFor(() => expect(nyse).not.toBeChecked())
    expect(await screen.findByText('Request validation failed')).toBeInTheDocument()
  })

  it('keeps at least one market selected', async () => {
    mockFetch({ ...signedIn, 'GET /preferences': json({ ...prefs, preferred_markets: ['NSE'] }) })
    renderRoute('/settings/preferences')
    expect(await screen.findByRole('checkbox', { name: 'NSE' })).toBeDisabled()
  })
})
