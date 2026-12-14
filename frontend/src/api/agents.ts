import type { Exchange } from '@/types/api'

import { api } from './client'
import type { Period } from './market'

export type MetricStatus = 'ok' | 'unavailable' | 'insufficient_data' | 'invalid_input'

export interface MetricValue {
  name: string
  value: number | null
  unit: string
  period: string | null
  formula: string
  inputs: Record<string, unknown>
  status: MetricStatus
  reason: string | null
}

export interface Finding {
  id: string
  title: string
  detail: string
  direction: 'positive' | 'negative' | 'neutral' | 'mixed'
  evidence: string[]
  confidence: 'high' | 'medium' | 'low'
}

export interface DataGap {
  field: string
  reason: string
  impact: string
}

export interface AgentProvenance {
  source: string
  source_url: string | null
  retrieved_at: string
  as_of_date: string | null
}

export interface AgentOutputBase {
  agent_name: string
  agent_version: string
  security: { symbol: string; exchange: Exchange; currency: string }
  analysis_period: Period
  generated_at: string
  inputs_summary: Record<string, unknown>
  metrics: MetricValue[]
  findings: Finding[]
  summary_text: string
  data_gaps: DataGap[]
  warnings: string[]
  provenance: AgentProvenance[]
  status: 'completed' | 'partial' | 'failed'
  llm_used: boolean
  duration_ms: number | null
  error: string | null
  disclaimer: string
}

export interface ChartMarker {
  date: string
  kind: 'macd_bullish' | 'macd_bearish' | 'golden_cross' | 'death_cross' | string
  panel: 'price' | 'macd'
  value: number | null
  label: string
}

export interface ChartData {
  dates: string[]
  series: Record<string, (number | null)[]>
  markers: ChartMarker[]
  rsi_bands: { overbought?: number; oversold?: number }
  units: Record<string, string>
}

export interface MethodologyEntry {
  indicator: string
  formula: string
  period: string
  notes: string | null
}

export interface TechnicalConfig {
  sma_periods: number[]
  ema_periods: number[]
  rsi_period: number
  macd_fast: number
  macd_slow: number
  macd_signal: number
  volatility_windows: number[]
  trend_window: number
  trend_short_window: number
  overbought: number
  oversold: number
  volatility_regime_band_pct: number
}

export interface TechnicalOutput extends AgentOutputBase {
  trend: 'upward' | 'downward' | 'mixed' | null
  macd_crossovers: { date: string; kind: 'bullish' | 'bearish'; sessions_ago: number }[]
  chart_data: ChartData | null
  methodology: MethodologyEntry[]
  config: TechnicalConfig | null
}

export const technicalKey = (exchange: string, symbol: string, period: Period) =>
  ['agent', 'technical', exchange, symbol, period] as const

export function runTechnical(exchange: Exchange | string, symbol: string, period: Period) {
  return api.post<TechnicalOutput>('/agents/technical/run', {
    exchange: exchange.toUpperCase(),
    symbol,
    period,
  })
}

// ------------------------------------------------------------------ News & Sentiment agent

export type SentimentLabel = 'positive' | 'negative' | 'neutral'
export type Confidence = 'high' | 'medium' | 'low'
export type NewsSourceType = 'news' | 'official_announcement' | 'regulatory_filing'
export const EVENT_TYPES = [
  'earnings_results',
  'guidance',
  'acquisition_merger',
  'partnership_contract',
  'product_launch',
  'management_change',
  'regulatory_legal',
  'dividend_buyback',
  'credit_rating',
  'layoffs_restructuring',
  'other',
] as const
export type EventType = (typeof EVENT_TYPES)[number]
export const NEWS_WINDOWS = [7, 30, 90] as const
export type NewsWindow = (typeof NEWS_WINDOWS)[number]

export interface NewsArticleOut {
  id: string
  headline: string
  summary: string
  summary_method: 'llm' | 'description' | 'headline'
  url: string
  source_name: string | null
  source_type: NewsSourceType
  provider: string
  published_at: string | null
  retrieved_at: string
  sentiment: SentimentLabel | null
  confidence: Confidence | null
  method: 'llm' | 'finbert' | 'llm_low_confidence' | 'unavailable'
  rationale: string | null
  finbert: { label: SentimentLabel; probabilities: Record<string, number> } | null
  llm_label: SentimentLabel | null
  llm_confidence: Confidence | null
  events: EventType[]
  entities: { counterparty: string | null; deal_value: string | null; dates: string[] }
  flags: string[]
  cluster_id: string | null
  from_cache: boolean
}

export interface EventSource {
  article_id: string
  source_name: string | null
  source_type: NewsSourceType
  url: string
  published_at: string | null
}

export interface CorporateEvent {
  cluster_id: string
  event_type: EventType
  title: string
  earliest_published_at: string | null
  sources: EventSource[]
  official_confirmed: boolean
  confirmation: 'Confirmed by official announcement' | 'Reported by media only'
  verification: 'verified' | 'unverified'
  unverified_reasons: string[]
  has_conflicts: boolean
  sentiment: SentimentLabel | null
}

export interface NewsConflict {
  cluster_id: string
  event_title: string
  field: 'deal_value' | 'date' | 'counterparty' | 'outcome'
  values_by_source: { source: string; url: string; value: string }[]
  method: 'llm' | 'rule'
}

export interface SentimentAggregate {
  article_count: number
  scored_count: number
  counts: Record<'positive' | 'negative' | 'neutral' | 'unavailable', number>
  shares: Record<SentimentLabel, number | null>
  recency_weighted_score: number | null
  half_life_days: number
  score_explanation: string
}

export interface TimelinePoint {
  date: string
  positive: number
  negative: number
  neutral: number
  mean_score: number | null
}

export interface NewsSentimentOutput extends AgentOutputBase {
  articles: NewsArticleOut[]
  corporate_events: CorporateEvent[]
  conflicts: NewsConflict[]
  aggregate: SentimentAggregate | null
  timeline: TimelinePoint[]
  window_days: number | null
  news_available: boolean
  news_reason: string | null
  methods: Record<string, string>
}

export const newsAgentKey = (exchange: string, symbol: string, days: number) =>
  ['agent', 'news', exchange, symbol, days] as const

export function runNews(exchange: Exchange | string, symbol: string, days: number) {
  return api.post<NewsSentimentOutput>('/agents/news/run', {
    exchange: exchange.toUpperCase(),
    symbol,
    days,
  })
}

// ------------------------------------------------------------------ Risk agent

export type Severity = 'low' | 'medium' | 'high'

export interface RiskFlag {
  id: string
  category: 'market' | 'financial' | 'sector' | 'information' | 'event'
  severity: Severity
  title: string
  detail: string
  evidence: string[]
  general: boolean
}

export interface ConflictEvidence {
  agent: 'fundamental' | 'technical' | 'news_sentiment' | 'risk'
  statement: string
  metrics: Record<string, number | string | null>
}

export interface CrossAgentConflict {
  rule_id: string
  title: string
  finding_a: ConflictEvidence
  finding_b: ConflictEvidence
  note: string
}

export interface Scenario {
  title: string
  description: string
  based_on: string[]
  method: 'llm' | 'template'
}

export interface DataConfidence {
  level: Confidence
  score: number
  components: { name: string; points: number; max_points: number; detail: string }[]
}

export interface DrawdownInfo {
  max_drawdown: number | null
  peak_date: string | null
  peak_close: number | null
  trough_date: string | null
  trough_close: number | null
  recovery_date: string | null
  recovered: boolean
  peak_to_trough_days: number | null
  peak_to_recovery_days: number | null
  reason: string | null
}

export interface RiskOutput extends AgentOutputBase {
  drawdown: DrawdownInfo | null
  drawdown_chart: { dates: string[]; drawdown: number[]; close: number[] } | null
  return_histogram: {
    bin_edges: number[]
    counts: number[]
    var: number | null
    cvar: number | null
    n_returns: number
  } | null
  risk_flags: RiskFlag[]
  cross_agent_conflicts: CrossAgentConflict[]
  scenarios: Scenario[]
  data_confidence: DataConfidence | null
  limitations: string[]
  sector_considerations: string[]
  agent_statuses: Record<string, string>
  benchmark: Record<string, string | null>
  methodology: { metric: string; formula: string; notes: string | null }[]
}

export const riskKey = (exchange: string, symbol: string, period: Period) =>
  ['agent', 'risk', exchange, symbol, period] as const

export function runRisk(exchange: Exchange | string, symbol: string, period: Period) {
  return api.post<RiskOutput>('/agents/risk/run', {
    exchange: exchange.toUpperCase(),
    symbol,
    period,
  })
}

// ------------------------------------------------------------------ Fundamental agent

export interface FundamentalHistoryRow {
  metric: string
  unit: string
  higher_is_better: boolean | null
  values: { period_end: string; value: number | null }[]
  change_pct: number | null
  direction: 'improving' | 'declining' | 'stable' | 'n/a'
}

export interface FundamentalOutput extends AgentOutputBase {
  history: FundamentalHistoryRow[]
  peer_comparison: {
    peers: {
      symbol: string
      exchange: string
      name: string | null
      metrics: Record<string, number | null>
    }[]
    peers_with_data: Record<string, number>
    company: Record<string, number | null>
    peer_median: Record<string, number | null>
    position: Record<string, 'above' | 'below' | 'in_line' | 'unavailable'>
    note: string | null
  } | null
  currency_check: {
    price_currency: string
    statement_currency: string | null
    consistent: boolean
    note: string | null
  } | null
}

export const fundamentalKey = (exchange: string, symbol: string, period: Period) =>
  ['agent', 'fundamental', exchange, symbol, period] as const

export function runFundamental(exchange: Exchange | string, symbol: string, period: Period) {
  return api.post<FundamentalOutput>('/agents/fundamental/run', {
    exchange: exchange.toUpperCase(),
    symbol,
    period,
  })
}
