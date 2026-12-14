import type { Exchange } from '@/types/api'

import { api } from './client'

export type Period = '1M' | '3M' | '6M' | '1Y' | '3Y' | '5Y'
export const PERIODS: readonly Period[] = ['1M', '3M', '6M', '1Y', '3Y', '5Y']
export type StatementType = 'income' | 'balance' | 'cashflow'
export type StatementPeriod = 'annual' | 'quarterly'
export type ServedFrom = 'cache' | 'provider' | 'stale_cache' | 'none'

export interface Provenance {
  source: string | null
  source_url: string | null
  retrieved_at: string | null
}

export interface Freshness {
  last_trade_date: string | null
  age_hours: number | null
  is_stale: boolean
  stale_after: string | null
}

export interface SecurityDetail {
  security_id: string
  symbol: string
  exchange: Exchange
  name: string
  currency: string
  provider_symbol: string
  country: string | null
  sector: string | null
  industry: string | null
  isin: string | null
  is_active: boolean
  source: string
  source_url: string | null
  retrieved_at: string
}

export interface PriceBar {
  date: string
  open: number | null
  high: number | null
  low: number | null
  close: number | null
  adj_close: number | null
  volume: number | null
  flags: string[]
}

export interface PriceSummary {
  last_close: number | null
  last_close_date: string | null
  previous_close: number | null
  previous_close_date: string | null
  change: number | null
  change_pct: number | null
  reason: string | null
}

export interface ValidationReport {
  total_rows: number
  valid_rows: number
  missing_columns: string[]
  invalid_dates: { row: number; value: string }[]
  was_unsorted: boolean
  duplicates: { date: string; count: number; kind: string }[]
  missing: Record<string, string[]>
  inconsistent: { date: string; issue: string }[]
  extreme_moves: { date: string; previous_close: number; close: number; return_pct: number }[]
  gaps: { start: string; end: string; missing_business_days: number }[]
  quality_score: number
  is_usable: { usable: boolean; reason: string }
}

export interface PriceResponse {
  security: {
    security_id: string
    symbol: string
    exchange: Exchange
    name: string
    currency: string
  }
  period: Period
  interval: string
  start: string
  end: string
  currency: string
  price_basis: 'raw' | 'adjusted'
  bars: PriceBar[]
  summary: PriceSummary
  validation: ValidationReport
  provenance: Provenance
  freshness: Freshness
  served_from: ServedFrom
  notes: string[]
}

export interface CompanyProfile {
  name: string | null
  description: string | null
  sector: string | null
  industry: string | null
  exchange: string
  country: string | null
  website: string | null
  employees: number | null
  market_cap: number | null
  shares_outstanding: number | null
  currency: string
}

export interface ProfileResponse {
  available: boolean
  reason: string | null
  profile: CompanyProfile | null
  unavailable_fields: string[]
  provenance: Provenance
  freshness: Freshness | null
  served_from: ServedFrom
}

export interface StatementPeriodData {
  fiscal_period_end: string
  items: Record<string, number | null>
  unavailable_items: string[]
  derived_items: Record<string, { derived: true; formula: string }>
  validation_flags: string[]
}

export interface FinancialsResponse {
  statement: StatementType
  period: StatementPeriod
  available: boolean
  reason: string | null
  currency: string
  reported_currency: string | null
  unit: string
  scale: number
  canonical_items: string[]
  periods: StatementPeriodData[]
  unavailable_items: string[]
  validation_flags: string[]
  provenance: Provenance
  served_from: ServedFrom
  notes: string[]
}

const base = (exchange: string, symbol: string) =>
  `/securities/${encodeURIComponent(exchange)}/${encodeURIComponent(symbol)}`

export const marketKeys = {
  security: (ex: string, sym: string) => ['security', ex, sym] as const,
  prices: (ex: string, sym: string, period: Period) => ['prices', ex, sym, period] as const,
  profile: (ex: string, sym: string) => ['profile', ex, sym] as const,
  financials: (ex: string, sym: string, st: StatementType, p: StatementPeriod) =>
    ['financials', ex, sym, st, p] as const,
}

export const getSecurity = (ex: string, sym: string) => api.get<SecurityDetail>(base(ex, sym))

export function getPrices(ex: string, sym: string, period: Period, refresh = false) {
  const qs = new URLSearchParams({ period, interval: '1d' })
  if (refresh) qs.set('refresh', 'true')
  return api.get<PriceResponse>(`${base(ex, sym)}/prices?${qs.toString()}`)
}

export function getProfile(ex: string, sym: string, refresh = false) {
  return api.get<ProfileResponse>(`${base(ex, sym)}/profile${refresh ? '?refresh=true' : ''}`)
}

export function getFinancials(
  ex: string,
  sym: string,
  statement: StatementType,
  period: StatementPeriod,
  refresh = false,
) {
  const qs = new URLSearchParams({ statement, period })
  if (refresh) qs.set('refresh', 'true')
  return api.get<FinancialsResponse>(`${base(ex, sym)}/financials?${qs.toString()}`)
}
