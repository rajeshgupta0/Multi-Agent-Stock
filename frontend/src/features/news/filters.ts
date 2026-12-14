import type { EventType, NewsArticleOut, NewsSourceType, SentimentLabel } from '@/api/agents'

export interface NewsFilters {
  sentiment: SentimentLabel | 'all'
  eventType: EventType | 'all'
  sourceType: NewsSourceType | 'all'
  from: string // yyyy-mm-dd, local date; '' = no bound
  to: string
  search: string
}

export const DEFAULT_FILTERS: NewsFilters = {
  sentiment: 'all',
  eventType: 'all',
  sourceType: 'all',
  from: '',
  to: '',
  search: '',
}

export const EVENT_LABEL: Record<EventType, string> = {
  earnings_results: 'Earnings / results',
  guidance: 'Guidance',
  acquisition_merger: 'Acquisition / merger',
  partnership_contract: 'Partnership / contract',
  product_launch: 'Product launch',
  management_change: 'Management change',
  regulatory_legal: 'Regulatory / legal',
  dividend_buyback: 'Dividend / buyback',
  credit_rating: 'Credit rating',
  layoffs_restructuring: 'Layoffs / restructuring',
  other: 'Other',
}

export const SOURCE_TYPE_LABEL: Record<NewsSourceType, string> = {
  news: 'News',
  official_announcement: 'Official announcement',
  regulatory_filing: 'Regulatory filing',
}

/** Local calendar date (yyyy-mm-dd) of an ISO timestamp, matching <input type="date">. */
export function localDay(iso: string): string {
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

export function applyFilters(articles: NewsArticleOut[], f: NewsFilters): NewsArticleOut[] {
  const q = f.search.trim().toLowerCase()
  return articles.filter((a) => {
    if (f.sentiment !== 'all' && a.sentiment !== f.sentiment) return false
    if (f.eventType !== 'all' && !a.events.includes(f.eventType)) return false
    if (f.sourceType !== 'all' && a.source_type !== f.sourceType) return false
    const day = localDay(a.published_at ?? a.retrieved_at)
    if (f.from && day < f.from) return false
    if (f.to && day > f.to) return false
    if (q && !a.headline.toLowerCase().includes(q)) return false
    return true
  })
}

export function isFiltered(f: NewsFilters): boolean {
  return JSON.stringify(f) !== JSON.stringify(DEFAULT_FILTERS)
}
