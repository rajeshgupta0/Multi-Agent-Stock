import { afterEach, beforeEach, vi } from 'vitest'

import { useAuthStore } from '@/store/auth'
import { apiError, json, mockFetch, TEST_USER, tokens } from '@/test/mockFetch'
import { resetStores } from '@/test/renderWithProviders'

import { API_BASE_URL, ApiError, api, setSessionExpiredHandler } from './client'

beforeEach(() => {
  resetStores()
  useAuthStore.getState().setSession('access-0', TEST_USER)
})
afterEach(() => setSessionExpiredHandler(() => {}))

function authHeader(init: RequestInit | undefined): string | undefined {
  return (init?.headers as Record<string, string> | undefined)?.['Authorization']
}

describe('api client', () => {
  it('sends JSON with credentials and the in-memory bearer token', async () => {
    const { calls } = mockFetch({ 'POST /things': json({ ok: true }) })
    expect(await api.post<{ ok: boolean }>('/things', { a: 1 })).toEqual({ ok: true })
    const init = calls[0]?.init
    expect(init?.credentials).toBe('include')
    expect(init?.body).toBe('{"a":1}')
    expect(authHeader(init)).toBe('Bearer access-0')
  })

  it('does not attach the token when auth is false', async () => {
    const { calls } = mockFetch({ 'POST /auth/login': json(tokens()) })
    await api.post('/auth/login', {}, { auth: false })
    expect(authHeader(calls[0]?.init)).toBeUndefined()
  })

  it('builds URLs from VITE_API_URL', async () => {
    const { fn } = mockFetch({ 'GET /x': json({}) })
    await api.get('/x')
    expect(fn.mock.calls[0]?.[0]).toBe(`${API_BASE_URL}/x`)
  })

  it('turns the standard error envelope into a typed ApiError', async () => {
    mockFetch({
      'GET /x': json({ error: { code: 'EMAIL_TAKEN', message: 'Taken', details: null } }, 409, {
        'X-Request-ID': 'req-1',
      }),
    })
    const error = await api.get('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 409,
      code: 'EMAIL_TAKEN',
      message: 'Taken',
      requestId: 'req-1',
    })
  })

  it('handles non-standard error bodies and network failures', async () => {
    mockFetch({ 'GET /x': new Response('Bad gateway', { status: 502 }) })
    expect(await api.get('/x').catch((e: unknown) => e)).toMatchObject({
      status: 502,
      code: 'HTTP_ERROR',
      details: 'Bad gateway',
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))),
    )
    expect(await api.get('/x').catch((e: unknown) => e)).toMatchObject({
      status: 0,
      code: 'NETWORK_ERROR',
    })
  })

  it('on 401 refreshes once and retries with the new token', async () => {
    let first = true
    const { calls } = mockFetch({
      'GET /me-data': (init) => {
        if (first) {
          first = false
          return apiError(401, 'UNAUTHORIZED', 'Access token has expired')
        }
        return authHeader(init) === 'Bearer access-2' ? json({ ok: 1 }) : apiError(401, 'X', 'x')
      },
      'POST /auth/refresh': json(tokens('access-2')),
    })
    expect(await api.get('/me-data')).toEqual({ ok: 1 })
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual([
      'GET /me-data',
      'POST /auth/refresh',
      'GET /me-data',
    ])
    expect(useAuthStore.getState().accessToken).toBe('access-2')
  })

  it('concurrent 401s share a single refresh request', async () => {
    let refreshed = false
    const { calls } = mockFetch({
      'GET /a': () => (refreshed ? json('a') : apiError(401, 'UNAUTHORIZED', 'expired')),
      'GET /b': () => (refreshed ? json('b') : apiError(401, 'UNAUTHORIZED', 'expired')),
      'POST /auth/refresh': async () => {
        await new Promise((r) => setTimeout(r, 10))
        refreshed = true
        return json(tokens('access-2'))
      },
    })
    expect(await Promise.all([api.get('/a'), api.get('/b')])).toEqual(['a', 'b'])
    expect(calls.filter((c) => c.path === '/auth/refresh')).toHaveLength(1)
  })

  it('when refresh fails: clears the session, calls the expiry handler, rethrows', async () => {
    const onExpired = vi.fn()
    setSessionExpiredHandler(onExpired)
    mockFetch({ 'GET /x': apiError(401, 'UNAUTHORIZED', 'expired') })
    const error = await api.get('/x').catch((e: unknown) => e)
    expect(error).toMatchObject({ status: 401 })
    expect(onExpired).toHaveBeenCalledOnce()
    expect(useAuthStore.getState()).toMatchObject({
      accessToken: null,
      user: null,
      status: 'anonymous',
    })
  })

  it('does not retry more than once', async () => {
    const { calls } = mockFetch({
      'GET /x': apiError(401, 'UNAUTHORIZED', 'still no'),
      'POST /auth/refresh': json(tokens('access-2')),
    })
    await expect(api.get('/x')).rejects.toMatchObject({ status: 401 })
    expect(calls.filter((c) => c.path === '/x')).toHaveLength(2)
  })

  it('returns null for 204 responses', async () => {
    mockFetch({ 'DELETE /watchlist/1': new Response(null, { status: 204 }) })
    expect(await api.delete('/watchlist/1')).toBeNull()
  })
})
