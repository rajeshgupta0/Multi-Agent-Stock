import { api } from '@/api/client'
import type { SecuritySummary, SupervisorAgent } from '@/types/api'

export type ReportFormat = 'pdf' | 'md' | 'json'

export const DOWNLOADS: { id: ReportFormat; label: string }[] = [
  { id: 'pdf', label: 'PDF' },
  { id: 'md', label: 'Markdown' },
]

export interface ReportItem {
  report_id: string
  task_id: string
  version: number
  status: 'generated' | 'partial' | 'failed'
  error: string | null
  generated_at: string
  completeness: number | null
  citation_coverage: number | null
  analysis_period: string
  task_status: string
  security: SecuritySummary
}

export interface MetricRef {
  agent: SupervisorAgent
  label: string
  value: number | null
  display: string
  period: string | null
}

export interface ReportStatement {
  text: string
  kind: 'fact' | 'calculated' | 'interpretation' | 'limitation'
  topic: string
  source_ids: string[]
}

export type SectionStatus = 'complete' | 'partial' | 'unavailable'

export interface ReportSection {
  id: string
  title: string
  status: SectionStatus
  unavailable_reason: string | null
  explanation: string | null
  explanation_method: 'llm' | 'template' | null
  statements: ReportStatement[]
  tables: {
    title: string
    columns: string[]
    rows: (MetricRef | string)[][]
    note: string | null
  }[]
  charts: { id: string; title: string; rendered: boolean; reason: string | null }[]
  news: {
    headline: string
    summary: string
    source_name: string
    url: string
    published_at: string | null
    sentiment: string | null
    source_id: string
  }[]
  conflicts: {
    type: 'divergent_signals' | 'contradiction' | 'data_conflict'
    topic: string
    sides: { agent: SupervisorAgent; statement: string }[]
    why_it_matters: string
  }[]
}

export interface ReportSource {
  source_id: string
  number: number
  source_type: string
  title: string
  source_name: string
  url: string | null
  published_at: string | null
  retrieved_at: string
  as_of: string | null
}

export interface ReportDocument {
  title: string
  meta: {
    company: string
    ticker: string
    exchange: string
    currency: string | null
    analysis_period: string
    generated_at: string
    data_retrieved_from: string | null
    data_retrieved_to: string | null
  }
  executive_summary: string
  executive_summary_method: 'llm' | 'template'
  sections: ReportSection[]
  sources: ReportSource[]
  completeness: number
  citation_coverage: number
  disclaimer: string
}

export interface ReportDetail extends ReportItem {
  pdf_available: boolean
  report: ReportDocument | null
}

export const reportsKey = ['reports'] as const
export const reportKey = (reportId: string) => ['report', reportId] as const

export const listReports = () => api.get<{ items: ReportItem[] }>('/reports')

export const getReport = (reportId: string) =>
  api.get<ReportDetail>(`/reports/${encodeURIComponent(reportId)}`)

export const regenerateReport = (taskId: string) =>
  api.post<{ report_id: string; version: number }>(
    `/research/${encodeURIComponent(taskId)}/report/regenerate`,
  )

/** Same name as the server's Content-Disposition, e.g. INFY_NSE_2026-12-17_report.pdf. */
export function reportFilename(
  security: Pick<SecuritySummary, 'symbol' | 'exchange'>,
  generatedAt: string,
  format: ReportFormat,
): string {
  const day = new Date(generatedAt).toISOString().slice(0, 10)
  return `${security.symbol.replace(/[^\w.-]/g, '-')}_${security.exchange}_${day}_report.${format}`
}

/** Save the stored report through a temporary object URL (the API needs the Bearer header). */
export async function downloadReport(
  taskId: string,
  format: ReportFormat,
  filename: string,
): Promise<void> {
  const blob = await api.get<Blob>(
    `/research/${encodeURIComponent(taskId)}/report?format=${format}`,
    { responseType: 'blob', headers: { Accept: '*/*' } },
  )
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
