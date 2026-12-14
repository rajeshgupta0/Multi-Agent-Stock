import { vi } from 'vitest'

type Responder = (init: RequestInit | undefined, url: string) => Response | Promise<Response>

export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

export function apiError(status: number, code: string, message: string): Response {
  return json({ error: { code, message, details: null } }, status)
}

/**
 * Stub global fetch with handlers keyed by "METHOD /path" (path after /api/v1, no query).
 * Unmatched requests: /health answers ok, /auth/refresh answers 401, anything else 404.
 */
export function mockFetch(routes: Record<string, Responder | Response> = {}) {
  const calls: { method: string; path: string; init: RequestInit | undefined }[] = []
  const fn = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const method = (init?.method ?? 'GET').toUpperCase()
    const path = new URL(url).pathname.replace(/^\/api\/v1/, '')
    calls.push({ method, path, init })
    const handler = routes[`${method} ${path}`]
    if (handler instanceof Response) return handler.clone()
    if (handler) return handler(init, url)
    if (path === '/health') return json({ status: 'ok', db: 'ok', version: '0.1.0' })
    if (path === '/auth/refresh')
      return apiError(401, 'INVALID_REFRESH_TOKEN', 'Refresh token missing')
    return apiError(404, 'NOT_FOUND', 'Not Found')
  })
  vi.stubGlobal('fetch', fn)
  return { fn, calls }
}

export const TEST_USER = {
  user_id: '00000000-0000-4000-8000-000000000001',
  email: 'alice@example.com',
  full_name: 'Alice Example',
  is_active: true,
  created_at: '2026-12-01T10:00:00Z',
  last_login_at: '2026-12-02T09:00:00Z',
}

export function tokens(accessToken = 'access-1') {
  return { access_token: accessToken, token_type: 'bearer', expires_in: 900, user: TEST_USER }
}
