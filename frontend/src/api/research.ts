import { API_BASE_URL, api } from '@/api/client'
import type { CrossAgentConflict, NewsConflict } from '@/api/agents'
import type { AnalysisPeriod, Exchange, ResearchTask } from '@/types/api'

export type AgentKey = 'fundamental' | 'technical' | 'news_sentiment' | 'risk'
export type ThemeKey = 'financial_health' | 'price_trend_momentum' | 'news_events' | 'risk'

export interface EvidenceLink {
  agent: AgentKey
  ref: string
  kind: 'metric' | 'url' | 'text'
  value: number | null
  unit: string | null
}

export interface ThemedFinding {
  id: string
  theme: ThemeKey
  title: string
  detail: string
  direction: 'positive' | 'negative' | 'neutral' | 'mixed'
  confidence: 'high' | 'medium' | 'low'
  agents: AgentKey[]
  merged_ids: string[]
  evidence: EvidenceLink[]
}

export interface ThemeGroup {
  theme: ThemeKey
  label: string
  findings: ThemedFinding[]
  available: boolean
  reason: string | null
}

export interface AgentCoverage {
  agent: AgentKey
  requested: boolean
  status: 'completed' | 'partial' | 'failed' | 'timeout' | 'skipped' | 'missing'
  error: string | null
  duration_ms: number | null
}

export interface SupervisorOutput {
  company_name: string
  executive_summary: string
  summary_method: 'llm' | 'template'
  themes: ThemeGroup[]
  cross_agent_conflicts: CrossAgentConflict[]
  news_conflicts: NewsConflict[]
  coverage: {
    agents: AgentCoverage[]
    succeeded: AgentKey[]
    failed: AgentKey[]
    ratio: number
  } | null
  generated_at: string
  disclaimer: string
  warnings: string[]
}

export interface AgentRunOut {
  agent_name: string
  agent_version: string | null
  status: string
  duration_ms: number | null
  error: string | null
}

export interface ResearchTaskDetail extends ResearchTask {
  agent_outputs: Record<string, unknown>
  supervisor_output: SupervisorOutput | null
  data_snapshot_ids: Record<string, unknown>
  agent_runs: AgentRunOut[]
}

export interface ResearchAccepted {
  task_id: string
  status: string
  existing: boolean
  events_url: string
  task_url: string
}

export const TERMINAL_STATUSES = new Set(['completed', 'partial', 'failed'])
export const researchTaskKey = (taskId: string) => ['research-task', taskId] as const

export function startResearch(body: {
  exchange: Exchange | string
  symbol: string
  period?: AnalysisPeriod
  agents?: ('fundamental' | 'technical' | 'news' | 'risk')[]
}) {
  return api.post<ResearchAccepted>('/research', {
    ...body,
    exchange: body.exchange.toUpperCase(),
    symbol: body.symbol.toUpperCase(),
  })
}

export const rerunResearch = (taskId: string) =>
  api.post<ResearchAccepted>(`/research/${encodeURIComponent(taskId)}/rerun`)

export const getResearchDetail = (taskId: string) =>
  api.get<ResearchTaskDetail>(`/research/${encodeURIComponent(taskId)}`)

export const getEventsToken = (taskId: string) =>
  api.post<{ token: string; expires_in: number }>(
    `/research/${encodeURIComponent(taskId)}/events-token`,
  )

export function eventsUrl(taskId: string, token: string): string {
  return `${API_BASE_URL}/research/${encodeURIComponent(taskId)}/events?token=${encodeURIComponent(token)}`
}
