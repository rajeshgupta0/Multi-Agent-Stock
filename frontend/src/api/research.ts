import { API_BASE_URL, api } from '@/api/client'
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
  status: 'completed' | 'partial' | 'unavailable' | 'skipped'
  error: string | null
  duration_ms: number | null
}

/** The Supervisor's short agent names (News is `news` here, `news_sentiment` in outputs). */
export type SupervisorAgent = 'fundamental' | 'technical' | 'news' | 'risk'

export interface ConflictSide {
  agent: SupervisorAgent
  statement: string
  evidence: string[]
}

export interface ResearchConflict {
  id: string
  agents: SupervisorAgent[]
  topic: string
  finding_a: ConflictSide
  finding_b: ConflictSide
  other_findings: ConflictSide[]
  type: 'divergent_signals' | 'contradiction' | 'data_conflict'
  needs_attention_because: string
  severity: 'low' | 'medium' | 'high'
}

/** The Supervisor's consolidated result (only the fields the app reads directly). */
export interface ConsolidatedResearch {
  overall_status: 'completed' | 'partial' | 'failed'
  reason: string | null
  unavailable_sections: { agent: SupervisorAgent; reason: string }[]
  warnings: string[]
}

/** Written by the report module from the consolidated result. */
export interface ReportSummary {
  company: string
  executive_summary: string
  summary_method: 'llm' | 'template'
  themes: ThemeGroup[]
  conflicts: ResearchConflict[]
  coverage: {
    agents: AgentCoverage[]
    succeeded: AgentKey[]
    failed: AgentKey[]
    ratio: number
  }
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
  supervisor_output: ConsolidatedResearch | null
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

export const getResearchSummary = (taskId: string) =>
  api.get<ReportSummary>(`/research/${encodeURIComponent(taskId)}/summary`)

export const getEventsToken = (taskId: string) =>
  api.post<{ token: string; expires_in: number }>(
    `/research/${encodeURIComponent(taskId)}/events-token`,
  )

export function eventsUrl(taskId: string, token: string): string {
  return `${API_BASE_URL}/research/${encodeURIComponent(taskId)}/events?token=${encodeURIComponent(token)}`
}
