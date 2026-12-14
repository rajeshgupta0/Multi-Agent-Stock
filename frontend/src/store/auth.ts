import { create } from 'zustand'

import type { User } from '@/types/api'

export type AuthStatus = 'idle' | 'restoring' | 'authenticated' | 'anonymous'

interface AuthState {
  /** Short-lived access token, kept IN MEMORY ONLY (never localStorage/sessionStorage). */
  accessToken: string | null
  user: User | null
  status: AuthStatus
  setSession: (accessToken: string, user: User) => void
  setUser: (user: User) => void
  clearSession: () => void
  setStatus: (status: AuthStatus) => void
}

export const useAuthStore = create<AuthState>()((set) => ({
  accessToken: null,
  user: null,
  status: 'idle',
  setSession: (accessToken, user) => set({ accessToken, user, status: 'authenticated' }),
  setUser: (user) => set({ user }),
  clearSession: () => set({ accessToken: null, user: null, status: 'anonymous' }),
  setStatus: (status) => set({ status }),
}))

/** Non-hook accessors for code outside React (the API client). */
export const authState = {
  token: (): string | null => useAuthStore.getState().accessToken,
  setSession: (accessToken: string, user: User): void =>
    useAuthStore.getState().setSession(accessToken, user),
  clear: (): void => useAuthStore.getState().clearSession(),
}
