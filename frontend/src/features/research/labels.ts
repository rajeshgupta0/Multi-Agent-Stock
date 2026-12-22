import type { AgentKey } from '@/api/research'
import type { ResearchStatus, SupervisorAgent } from '@/types/api'

export const AGENT_LABEL: Record<AgentKey, string> = {
  fundamental: 'Fundamental',
  technical: 'Technical',
  news_sentiment: 'News & Sentiment',
  risk: 'Risk',
}
export const SHORT_AGENT_LABEL: Record<SupervisorAgent, string> = {
  fundamental: 'Fundamental',
  technical: 'Technical',
  news: 'News & Sentiment',
  risk: 'Risk',
}
export const AGENT_TAB: Record<AgentKey, string> = {
  fundamental: 'fundamentals',
  technical: 'technical',
  news_sentiment: 'news',
  risk: 'risk',
}
export const ANALYSIS_LABEL: Record<SupervisorAgent, string> = {
  fundamental: 'Fundamental Analysis',
  technical: 'Technical Analysis',
  news: 'News Analysis',
  risk: 'Risk Analysis',
}

export function formatDuration(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

/** The Module 9 labels. "Completed" also means the report is finished. */
export const STATUS_LABEL: Record<ResearchStatus, string> = {
  queued: 'Pending',
  running: 'In Progress',
  completed: 'Completed',
  partial: 'Partial',
  failed: 'Failed',
}
