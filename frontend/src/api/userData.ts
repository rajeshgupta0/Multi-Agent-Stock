import type {
  Exchange,
  Preferences,
  PreferencesInput,
  ResearchPage,
  ResearchStatus,
  ResearchTask,
  SearchResponse,
  WatchlistItem,
} from '@/types/api'

import { api } from './client'

// ------------------------------------------------------------------ watchlist

export const watchlistKey = ['watchlist'] as const

export async function getWatchlist(): Promise<WatchlistItem[]> {
  return (await api.get<{ items: WatchlistItem[] }>('/watchlist')).items
}

export type AddToWatchlistInput =
  | { security_id: string; note?: string | null }
  | { symbol: string; exchange: Exchange; note?: string | null }

export const addToWatchlist = (input: AddToWatchlistInput) =>
  api.post<WatchlistItem>('/watchlist', input)

export const updateWatchlistNote = (id: string, note: string | null) =>
  api.patch<WatchlistItem>(`/watchlist/${encodeURIComponent(id)}`, { note })

export const removeFromWatchlist = (id: string) =>
  api.delete<null>(`/watchlist/${encodeURIComponent(id)}`)

// ------------------------------------------------------------------ preferences

export const preferencesKey = ['preferences'] as const

export const getPreferences = () => api.get<Preferences>('/preferences')
export const putPreferences = (input: PreferencesInput) =>
  api.put<Preferences>('/preferences', input)

// ------------------------------------------------------------------ research

export interface ResearchFilters {
  page: number
  size: number
  symbol?: string // exact ticker
  q?: string // part of the company name or ticker
  status?: ResearchStatus | ''
  exchange?: Exchange | ''
}

export const researchKey = (params: ResearchFilters) => ['research', params] as const

export function getResearchPage(params: ResearchFilters): Promise<ResearchPage> {
  const qs = new URLSearchParams({ page: String(params.page), size: String(params.size) })
  for (const key of ['symbol', 'q', 'status', 'exchange'] as const) {
    const value = params[key]?.trim()
    if (value) qs.set(key, value)
  }
  return api.get<ResearchPage>(`/research?${qs.toString()}`)
}

export const getResearchTask = (taskId: string) =>
  api.get<ResearchTask>(`/research/${encodeURIComponent(taskId)}`)

export const deleteResearchTask = (taskId: string) =>
  api.delete<null>(`/research/${encodeURIComponent(taskId)}`)

// ------------------------------------------------------------------ securities

export function searchSecurities(q: string, exchanges?: Exchange[]): Promise<SearchResponse> {
  const qs = new URLSearchParams({ q })
  if (exchanges?.length) qs.set('exchanges', exchanges.join(','))
  return api.get<SearchResponse>(`/securities/search?${qs.toString()}`)
}
