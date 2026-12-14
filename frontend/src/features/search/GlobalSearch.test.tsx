import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach } from 'vitest'

import { apiError, json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

const RESULTS = [
  { symbol: 'INFY', name: 'Infosys Limited', exchange: 'NSE', currency: 'INR' },
  { symbol: 'INFY', name: 'Infosys Limited', exchange: 'BSE', currency: 'INR' },
  {
    symbol: 'INFY',
    name: 'Infosys Limited American Depositary Shares',
    exchange: 'NYSE',
    currency: 'USD',
  },
].map((r) => ({
  ...r,
  security_id: `${r.exchange}-id`,
  sector: null,
  match_type: 'name_prefix',
  source: 'test',
}))

function nth<T>(items: T[], index: number): T {
  const item = items[index]
  if (item === undefined) throw new Error(`no item at index ${index}`)
  return item
}

const signedIn = { 'POST /auth/refresh': json(tokens()) }

beforeEach(() => {
  resetStores()
  localStorage.clear()
})

async function typeQuery(text: string) {
  const user = userEvent.setup()
  const box = await screen.findByRole('combobox')
  await user.click(box)
  await user.type(box, text)
  return { user, box }
}

describe('global search', () => {
  it('shows results with symbol, name, exchange badge and currency', async () => {
    const { calls } = mockFetch({
      ...signedIn,
      'GET /securities/search': json({
        query: 'Infosys',
        took_ms: 2,
        message: null,
        results: RESULTS,
      }),
    })
    renderRoute('/workspace')
    await typeQuery('Infosys')
    const options = await screen.findAllByRole('option')
    expect(options).toHaveLength(3)
    expect(options[0]).toHaveTextContent('INFY')
    expect(options[0]).toHaveTextContent('Infosys Limited')
    expect(within(nth(options, 0)).getByText('NSE')).toBeInTheDocument()
    expect(options[2]).toHaveTextContent('USD')
    // Debounced: one request for the whole word, not one per keystroke.
    expect(calls.filter((c) => c.path === '/securities/search')).toHaveLength(1)
  })

  it('supports ↑ ↓ Enter and Esc', async () => {
    mockFetch({
      ...signedIn,
      'GET /securities/search': json({ query: 'inf', took_ms: 2, message: null, results: RESULTS }),
    })
    const { router } = renderRoute('/workspace')
    const { user, box } = await typeQuery('inf')
    await screen.findAllByRole('option')

    await user.keyboard('{ArrowDown}')
    let options = screen.getAllByRole('option')
    expect(options[0]).toHaveAttribute('aria-selected', 'true')
    expect(box).toHaveAttribute('aria-activedescendant', nth(options, 0).id)

    await user.keyboard('{ArrowDown}{ArrowDown}')
    expect(screen.getAllByRole('option')[2]).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{ArrowDown}') // wraps to the top
    expect(screen.getAllByRole('option')[0]).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{ArrowUp}') // wraps to the bottom
    expect(screen.getAllByRole('option')[2]).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{ArrowUp}')
    options = screen.getAllByRole('option')
    expect(options[1]).toHaveAttribute('aria-selected', 'true')

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    expect(box).toHaveAttribute('aria-expanded', 'false')

    await user.keyboard('{ArrowDown}') // reopens and moves
    await screen.findAllByRole('option')
    await user.keyboard('{Enter}')
    await waitFor(() => expect(router.state.location.pathname).toBe('/stock/NSE/INFY'))
  })

  it('remembers chosen companies as recent searches', async () => {
    mockFetch({
      ...signedIn,
      'GET /securities/search': json({ query: 'inf', took_ms: 2, message: null, results: RESULTS }),
    })
    const { router } = renderRoute('/workspace')
    const { user } = await typeQuery('inf')
    await user.click(nth(await screen.findAllByRole('option'), 2))
    await waitFor(() => expect(router.state.location.pathname).toBe('/stock/NYSE/INFY'))

    await router.navigate('/workspace')
    // React Router 7 renders navigations in a transition, so the lazy page can replace the
    // search box after it first appears: re-query until the recent list opens.
    await waitFor(async () => {
      await user.click(screen.getByRole('combobox'))
      expect(screen.getByText('Recent searches')).toBeInTheDocument()
    })
    const [recent] = screen.getAllByRole('option')
    expect(recent).toHaveTextContent('NYSE')
  })

  it('shows the no-match message', async () => {
    mockFetch({
      ...signedIn,
      'GET /securities/search': json({
        query: 'xyzq',
        took_ms: 1,
        results: [],
        message: "No company found for 'xyzq'. Check the spelling or try the ticker symbol.",
      }),
    })
    renderRoute('/workspace')
    await typeQuery('xyzq')
    expect(await screen.findByText(/No company found for 'xyzq'/)).toBeInTheDocument()
  })

  it('shows a retry button when providers are down (503)', async () => {
    let attempts = 0
    mockFetch({
      ...signedIn,
      'GET /securities/search': () => {
        attempts += 1
        return attempts === 1
          ? apiError(503, 'PROVIDER_UNAVAILABLE', 'Market data providers are unavailable')
          : json({ query: 'tcs', took_ms: 1, message: null, results: [RESULTS[0]] })
      },
    })
    renderRoute('/workspace')
    const { user } = await typeQuery('tcs')
    expect(
      await screen.findByText('Market data providers are unavailable right now.'),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('option')).toHaveTextContent('INFY')
    expect(attempts).toBe(2)
  })
})
