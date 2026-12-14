import { beforeEach } from 'vitest'

import { login, logout, restoreSession } from '@/api/auth'
import { apiError, json, mockFetch, TEST_USER, tokens } from '@/test/mockFetch'
import { resetStores } from '@/test/renderWithProviders'

import { useAuthStore } from './auth'

beforeEach(() => {
  resetStores()
  localStorage.clear()
  sessionStorage.clear()
})

describe('auth store', () => {
  it('starts idle and anonymous', () => {
    expect(useAuthStore.getState()).toMatchObject({ accessToken: null, user: null, status: 'idle' })
  })

  it('setSession / clearSession', () => {
    useAuthStore.getState().setSession('tok', TEST_USER)
    expect(useAuthStore.getState()).toMatchObject({ accessToken: 'tok', status: 'authenticated' })
    useAuthStore.getState().clearSession()
    expect(useAuthStore.getState()).toMatchObject({
      accessToken: null,
      user: null,
      status: 'anonymous',
    })
  })

  it('restoreSession: a valid refresh cookie restores the session silently', async () => {
    const { calls } = mockFetch({ 'POST /auth/refresh': json(tokens('restored')) })
    await restoreSession()
    expect(useAuthStore.getState()).toMatchObject({
      accessToken: 'restored',
      status: 'authenticated',
      user: { email: 'alice@example.com' },
    })
    expect(calls[0]?.init?.credentials).toBe('include')
  })

  it('restoreSession: no/invalid cookie leaves the user anonymous', async () => {
    mockFetch({ 'POST /auth/refresh': apiError(401, 'INVALID_REFRESH_TOKEN', 'missing') })
    await restoreSession()
    expect(useAuthStore.getState().status).toBe('anonymous')
  })

  it('restoreSession runs only once even if called repeatedly', async () => {
    const { calls } = mockFetch({ 'POST /auth/refresh': json(tokens()) })
    await Promise.all([restoreSession(), restoreSession()])
    await restoreSession()
    expect(calls.filter((c) => c.path === '/auth/refresh')).toHaveLength(1)
  })

  it('never writes the access token to web storage', async () => {
    mockFetch({ 'POST /auth/login': json(tokens('secret-access-token')) })
    await login('alice@example.com', 'correct-horse-42')
    expect(useAuthStore.getState().accessToken).toBe('secret-access-token')
    const stored = JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage })
    expect(stored).not.toContain('secret-access-token')
  })

  it('logout clears the session even if the request fails', async () => {
    useAuthStore.getState().setSession('tok', TEST_USER)
    mockFetch({ 'POST /auth/logout': apiError(500, 'INTERNAL_ERROR', 'boom') })
    await expect(logout()).rejects.toBeDefined()
    expect(useAuthStore.getState().status).toBe('anonymous')
  })
})
