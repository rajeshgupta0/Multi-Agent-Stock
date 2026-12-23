import type {
  FundamentalOutput,
  NewsSentimentOutput,
  RiskOutput,
  TechnicalOutput,
} from '@/api/agents'
import { API_BASE_URL, api } from '@/api/client'
import type {
  AnalysisPeriod,
  Exchange,
  ResearchTask,
  SupervisorAgent,
  TaskStatus,
} from '@/types/api'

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
  agent_outputs: {
    fundamental?: FundamentalOutput | null
    technical?: TechnicalOutput | null
    news_sentiment?: NewsSentimentOutput | null
    risk?: RiskOutput | null
  }
  supervisor_output: ConsolidatedResearch | null
  data_snapshot_ids: Record<string, unknown>
  agent_runs: AgentRunOut[]
}

export interface ResearchAccepted {
  task_id: string
  status: string
  existing: boolean
  status_url: string
  events_url: string
  task_url: string
}

export const TERMINAL_STATUSES = new Set(['completed', 'partial', 'failed'])
export const researchTaskKey = (taskId: string) => ['research-task', taskId] as const
export const researchStatusKey = (taskId: string) => ['research-status', taskId] as const

/** One request starts the whole run; the Supervisor calls the agents, never the browser. */
export function startResearch(body: {
  exchange: Exchange | string
  symbol: string
  period?: AnalysisPeriod
}) {
  return api.post<ResearchAccepted>('/research', {
    ticker: body.symbol.toUpperCase(),
    market: body.exchange.toUpperCase(),
    ...(body.period ? { analysis_period: body.period } : {}),
  })
}

export const rerunResearch = (taskId: string) =>
  api.post<ResearchAccepted>(`/research/${encodeURIComponent(taskId)}/rerun`)

export const getResearchDetail = (taskId: string) =>
  api.get<ResearchTaskDetail>(`/research/${encodeURIComponent(taskId)}`)

export const getResearchStatus = (taskId: string) =>
  api.get<TaskStatus>(`/research/${encodeURIComponent(taskId)}/status`)

export const getResearchSummary = (taskId: string) =>
  api.get<ReportSummary>(`/research/${encodeURIComponent(taskId)}/summary`)

export const getEventsToken = (taskId: string) =>
  api.post<{ token: string; expires_in: number }>(
    `/research/${encodeURIComponent(taskId)}/events-token`,
  )

export function eventsUrl(taskId: string, token: string): string {
  return `${API_BASE_URL}/research/${encodeURIComponent(taskId)}/events?token=${encodeURIComponent(token)}`
}
