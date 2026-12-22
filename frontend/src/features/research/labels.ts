import type { AgentKey } from '@/api/research'
import type { SupervisorAgent } from '@/types/api'

export const AGENT_LABEL: Record<AgentKey, string> = {
  fundamental: 'Fundamental',
  technical: 'Technical',
  news_sentiment: 'News & Sentiment',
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
