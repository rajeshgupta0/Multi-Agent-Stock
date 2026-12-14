import { authState, useAuthStore } from '@/store/auth'
import type { TokenResponse, User } from '@/types/api'

import { api, refreshSession } from './client'

export interface RegisterInput {
  email: string
  password: string
  full_name?: string | null
}

export async function register(input: RegisterInput): Promise<User> {
  const res = await api.post<{ user: User }>('/auth/register', input, { auth: false })
  return res.user
}

export async function login(email: string, password: string): Promise<User> {
  const tokens = await api.post<TokenResponse>(
    '/auth/login',
    { email, password },
    { auth: false, retryOnUnauthorized: false },
  )
  authState.setSession(tokens.access_token, tokens.user)
  return tokens.user
}

export async function logout(): Promise<void> {
  try {
    await api.post<null>('/auth/logout', undefined, { auth: false, retryOnUnauthorized: false })
  } finally {
    authState.clear()
  }
}

let restoring: Promise<void> | null = null

/** On app load: silently restore the session from the refresh cookie (once). */
export function restoreSession(): Promise<void> {
  const { status, setStatus } = useAuthStore.getState()
  if (status === 'authenticated' || status === 'anonymous') return Promise.resolve()
  restoring ??= (async () => {
    setStatus('restoring')
    try {
      await refreshSession()
    } catch {
      authState.clear()
    }
  })()
  return restoring
}

/** Test helper: forget the memoised restore. */
export function resetRestoreForTests(): void {
  restoring = null
}

export async function getMe(): Promise<User> {
  return (await api.get<{ user: User }>('/auth/me')).user
}

export async function updateMe(full_name: string | null): Promise<User> {
  const user = (await api.patch<{ user: User }>('/auth/me', { full_name })).user
  useAuthStore.getState().setUser(user)
  return user
}

export async function changePassword(current_password: string, new_password: string) {
  await api.post<null>('/auth/me/change-password', { current_password, new_password })
}
