import { api } from '@/api/client'

export interface Ratio {
  part: number
  total: number
  value: number | null
}
export interface Timing {
  count: number
  median_seconds: number | null
  p90_seconds: number | null
}
export interface EvaluationMetrics {
  generated_at: string
  tasks_by_status: Record<string, number>
  agent_completion: Ratio
  agents: { agent: string; completion: Ratio; timing: Timing }[]
  task_timing: Timing
  citation_coverage: number | null
  report_completeness: number | null
  reports: number
  links_open: Ratio
  links_blocked: number
  links_unchecked: number
  cost: {
    tasks: number
    input_tokens: number
    output_tokens: number
    tokens_per_task: number | null
    cost_usd_per_task: number | null
    note: string
  }
  max_tasks: number
}

export const getAdminMetrics = (): Promise<EvaluationMetrics> => api.get('/admin/metrics')
