import { authState } from '@/store/auth'
import { reportService } from '@/store/service'
import type { ApiErrorBody, TokenResponse } from '@/types/api'

const DEFAULT_API_URL = 'http://localhost:8000/api/v1'

export const API_BASE_URL: string = (import.meta.env.VITE_API_URL ?? DEFAULT_API_URL).replace(
  /\/+$/,
  '',
)

/** Every failed API call rejects with this, whatever went wrong. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: unknown
  readonly requestId: string | null

  constructor(params: {
    status: number
    code: string
    message: string
    details?: unknown
    requestId?: string | null
  }) {
    super(params.message)
    this.name = 'ApiError'
    this.status = params.status
    this.code = params.code
    this.details = params.details ?? null
    this.requestId = params.requestId ?? null
  }
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (typeof value !== 'object' || value === null || !('error' in value)) return false
  const err = (value as { error: unknown }).error
  return (
    typeof err === 'object' &&
    err !== null &&
    typeof (err as { code?: unknown }).code === 'string' &&
    typeof (err as { message?: unknown }).message === 'string'
  )
}

export interface RequestOptions extends Omit<RequestInit, 'body' | 'headers'> {
  body?: unknown
  headers?: Record<string, string>
  /** Send the in-memory access token (default true). */
  auth?: boolean
  /** Retry once after refreshing the session on a 401 (default: same as `auth`). */
  retryOnUnauthorized?: boolean
  /** 'blob' returns the raw response body (downloads); default parses JSON. */
  responseType?: 'json' | 'blob'
}

async function parseJson(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text) as unknown
  } catch {
    return text
  }
}

// ------------------------------------------------------------------ session-expiry hook

type SessionExpiredHandler = () => void
let onSessionExpired: SessionExpiredHandler = () => {}

/** Registered by the app shell: clears UI state, shows a toast and navigates to /login. */
export function setSessionExpiredHandler(handler: SessionExpiredHandler): void {
  onSessionExpired = handler
}

// ------------------------------------------------------------------ refresh (single-flight)

let refreshInFlight: Promise<TokenResponse> | null = null

/**
 * POST /auth/refresh using the httpOnly cookie. Concurrent callers share ONE request: the
 * backend rotates the refresh token, and a second parallel refresh with the old cookie would
 * be treated as token theft (all sessions revoked).
 */
export function refreshSession(): Promise<TokenResponse> {
  refreshInFlight ??= rawRequest<TokenResponse>('/auth/refresh', {
    method: 'POST',
    auth: false,
    retryOnUnauthorized: false,
  })
    .then((tokens) => {
      authState.setSession(tokens.access_token, tokens.user)
      return tokens
    })
    .finally(() => {
      refreshInFlight = null
    })
  return refreshInFlight
}

// ------------------------------------------------------------------ requests

async function rawRequest<T>(path: string, options: RequestOptions): Promise<T> {
  const {
    body,
    headers = {},
    auth = true,
    retryOnUnauthorized: _retry,
    responseType = 'json',
    ...init
  } = options
  const finalHeaders: Record<string, string> = { Accept: 'application/json', ...headers }
  if (body !== undefined) finalHeaders['Content-Type'] = 'application/json'
  const token = auth ? authState.token() : null
  if (token) finalHeaders['Authorization'] = `Bearer ${token}`

  const url = `${API_BASE_URL}${path.startsWith('/') ? path : `/${path}`}`

  let response: Response
  try {
    response = await fetch(url, {
      credentials: 'include',
      ...init,
      headers: finalHeaders,
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    })
  } catch (cause) {
    if (!init.signal?.aborted) reportService('unreachable')
    throw new ApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Could not reach the StockSage server. Check your connection and try again.',
      details: cause instanceof Error ? cause.message : null,
    })
  }

  const requestId = response.headers.get('X-Request-ID')
  if (response.ok && responseType === 'blob') return (await response.blob()) as T
  const payload = response.status === 204 ? null : await parseJson(response)

  if (!response.ok) {
    if (isApiErrorBody(payload)) {
      if (payload.error.code === 'DATABASE_UNAVAILABLE') reportService('database')
      throw new ApiError({
        status: response.status,
        code: payload.error.code,
        message: payload.error.message,
        details: payload.error.details,
        requestId,
      })
    }
    throw new ApiError({
      status: response.status,
      code: 'HTTP_ERROR',
      message: `Request failed with status ${response.status}`,
      details: payload,
      requestId,
    })
  }

  return payload as T
}

/**
 * fetch wrapper: JSON in/out, cookies included, Bearer token attached, standard errors
 * turned into `ApiError`. On a 401 it refreshes the session once and retries once; if the
 * refresh fails the session is cleared and the session-expired handler runs.
 */
export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const auth = options.auth ?? true
  const retry = options.retryOnUnauthorized ?? auth
  try {
    return await rawRequest<T>(path, options)
  } catch (error) {
    if (!(retry && error instanceof ApiError && error.status === 401)) throw error
    try {
      await refreshSession()
    } catch {
      authState.clear()
      onSessionExpired()
      throw error
    }
    return rawRequest<T>(path, { ...options, retryOnUnauthorized: false })
  }
}

export const api = {
  get: <T>(path: string, options?: RequestOptions) =>
    apiRequest<T>(path, { ...options, method: 'GET' }),
  post: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    apiRequest<T>(path, { ...options, method: 'POST', body }),
  put: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    apiRequest<T>(path, { ...options, method: 'PUT', body }),
  patch: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    apiRequest<T>(path, { ...options, method: 'PATCH', body }),
  delete: <T>(path: string, options?: RequestOptions) =>
    apiRequest<T>(path, { ...options, method: 'DELETE' }),
}
