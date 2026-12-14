import type { AgentKey } from '@/api/research'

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
