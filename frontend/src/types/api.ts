/** Standard backend error envelope: {"error": {"code", "message", "details"}}. */
export interface ApiErrorBody {
  error: {
    code: string
    message: string
    details: unknown
  }
}

export type Exchange = 'NSE' | 'BSE' | 'NYSE' | 'NASDAQ'
export const EXCHANGES: readonly Exchange[] = ['NSE', 'BSE', 'NYSE', 'NASDAQ']

export type AnalysisPeriod = '1M' | '3M' | '6M' | '1Y' | '3Y' | '5Y'
export const ANALYSIS_PERIODS: readonly AnalysisPeriod[] = ['1M', '3M', '6M', '1Y', '3Y', '5Y']

export type PriceInterval = '1d' | '1wk' | '1mo'
export type ThemePreference = 'light' | 'dark' | 'system'
export type ResearchStatus = 'queued' | 'running' | 'completed' | 'partial' | 'failed'

export interface User {
  user_id: string
  email: string
  full_name: string | null
  is_active: boolean
  created_at: string
  last_login_at: string | null
}

export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
  user: User
}

export interface SecuritySummary {
  security_id: string
  symbol: string
  exchange: Exchange
  name: string
  currency: string
}

export interface SecurityMatch {
  security_id: string | null
  symbol: string
  name: string
  exchange: Exchange
  currency: string
  sector: string | null
  match_type: 'exact_symbol' | 'symbol_prefix' | 'name_prefix' | 'fuzzy_name' | 'provider'
  source: string
}

export interface SearchResponse {
  query: string
  results: SecurityMatch[]
  took_ms: number
  message: string | null
}

export interface WatchlistItem {
  id: string
  note: string | null
  added_at: string
  security: SecuritySummary
}

export interface Preferences {
  preferred_markets: Exchange[]
  default_exchange: Exchange | null
  analysis_period: AnalysisPeriod
  price_interval: PriceInterval
  theme: ThemePreference | null
  updated_at: string
  onboarded_at?: string | null
}

export type PreferencesInput = Omit<Preferences, 'updated_at' | 'onboarded_at'>

export type StageName =
  'data' | 'fundamental' | 'technical' | 'news_sentiment' | 'risk' | 'synthesis' | 'report'
export type StageStatus =
  | 'pending'
  | 'running'
  | 'retrying'
  | 'completed'
  | 'partial'
  | 'failed'
  | 'unavailable'
  | 'timeout' // tasks run before the LangGraph Supervisor
  | 'skipped'

/** The Supervisor's short agent names (News is `news` here, `news_sentiment` in outputs). */
export type SupervisorAgent = 'fundamental' | 'technical' | 'news' | 'risk'
export type AgentStatus =
  'pending' | 'running' | 'retrying' | 'completed' | 'failed' | 'unavailable' | 'skipped'

export interface AgentStatusInfo {
  name: SupervisorAgent
  status: AgentStatus
  retry_count: number
  max_attempts: number
  last_error_kind: string | null
  last_error_message: string | null
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  detail: string | null
}

/** Live status: the body of GET /research/{id}/status and of every `status` event. */
export interface TaskStatus {
  task_id: string
  overall_status: ResearchStatus
  current_step: string | null
  agents: AgentStatusInfo[]
  warnings: string[]
  report: { status: StageStatus; detail: string | null }
  error: string | null
  updated_at: string | null
}

/** The newest report version of a task. */
export interface ReportRef {
  report_id: string
  version: number
  status: 'generated' | 'partial' | 'failed'
  generated_at: string
  error: string | null
}

export interface StageProgress {
  status: StageStatus
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  detail: string | null
}

export interface ResearchProgress {
  seq?: number
  stage?: string
  updated_at?: string | null
  stages?: Partial<Record<StageName, StageProgress>>
}

export interface CoverageSummary {
  succeeded: string[]
  failed: string[]
  ratio: number
}

export interface ResearchTask {
  task_id: string
  status: ResearchStatus
  analysis_period: AnalysisPeriod
  requested_agents: string[]
  started_at: string | null
  completed_at: string | null
  error: string | null
  created_at: string
  security: SecuritySummary
  rerun_of?: string | null
  llm_tokens_used?: number
  progress?: ResearchProgress
  coverage?: CoverageSummary | null
  agent_status?: Record<SupervisorAgent, AgentStatus>
  report?: ReportRef | null
}

export interface ResearchPage {
  items: ResearchTask[]
  page: number
  size: number
  total: number
}
