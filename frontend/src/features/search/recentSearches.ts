import type { Exchange } from '@/types/api'

/** Companies the user opened from search, newest first. Stored per user in localStorage
 * (only symbols and names — nothing sensitive). */
export interface RecentSearch {
  symbol: string
  exchange: Exchange
  name: string
  currency: string
}

const MAX_RECENT = 8
const key = (userId: string | undefined) => `stocksage-recent-searches:${userId ?? 'anon'}`

export function readRecentSearches(userId: string | undefined): RecentSearch[] {
  try {
    const raw = localStorage.getItem(key(userId))
    const parsed: unknown = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? (parsed as RecentSearch[]).slice(0, MAX_RECENT) : []
  } catch {
    return []
  }
}

export function addRecentSearch(userId: string | undefined, item: RecentSearch): RecentSearch[] {
  const next = [
    item,
    ...readRecentSearches(userId).filter(
      (r) => !(r.symbol === item.symbol && r.exchange === item.exchange),
    ),
  ].slice(0, MAX_RECENT)
  try {
    localStorage.setItem(key(userId), JSON.stringify(next))
  } catch {
    // storage unavailable: recents just won't persist
  }
  return next
}
