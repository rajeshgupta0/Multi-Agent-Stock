import { api } from '@/api/client'
import type { AnalysisPeriod, ResearchTask, SecuritySummary } from '@/types/api'

export interface WatchlistCard {
  item_id: string
  security: SecuritySummary
  currency: string
  last_close: number | null
  last_trade_date: string | null
  previous_close: number | null
  change_pct: number | null
  sparkline: { dates: string[]; closes: number[] } | null
  source: string | null
  retrieved_at: string | null
  is_stale: boolean
  reason: string | null
}

export interface WorkspaceSummary {
  generated_at: string
  watchlist: WatchlistCard[]
  recent_research: ResearchTask[]
  recent_reports: {
    report_id: string
    task_id: string
    status: string
    generated_at: string
    security: SecuritySummary
  }[]
  freshness: {
    oldest_retrieved_at: string | null
    newest_retrieved_at: string | null
    stale_count: number
    missing_count: number
    total: number
  }
}

export const workspaceKey = ['workspace-summary'] as const
export const getWorkspaceSummary = () => api.get<WorkspaceSummary>('/workspace/summary')

export interface CompareMetric {
  agent: string
  name: string
  value: number | null
  unit: string | null
  period?: string | null
  reason?: string | null
}

export interface CompareSeries {
  key: string
  security: SecuritySummary
  bars: number
  source: string | null
  retrieved_at: string | null
  served_from: string
  rebased: number[]
  period_change_pct: number | null
  task_id: string | null
  task_period: string | null
  task_completed_at: string | null
  metrics: CompareMetric[]
  reason?: string | null
}

export interface CompareResponse {
  currency: string
  period: AnalysisPeriod
  dates: string[]
  series: CompareSeries[]
  price_basis: string
  note: string | null
}

export const compareKey = (keys: string[], period: string) => ['compare', keys, period] as const

export function getCompare(keys: string[], period: string): Promise<CompareResponse> {
  const qs = new URLSearchParams({ securities: keys.join(','), period })
  return api.get<CompareResponse>(`/compare?${qs.toString()}`)
}
