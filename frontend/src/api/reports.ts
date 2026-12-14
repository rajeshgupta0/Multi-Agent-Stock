import { api } from '@/api/client'
import type { SecuritySummary } from '@/types/api'

export type ReportFormat = 'html' | 'pdf' | 'md' | 'json'

export const REPORT_FORMATS: { id: ReportFormat; label: string; ext: string }[] = [
  { id: 'pdf', label: 'PDF', ext: 'pdf' },
  { id: 'html', label: 'HTML', ext: 'html' },
  { id: 'md', label: 'Markdown', ext: 'md' },
  { id: 'json', label: 'JSON', ext: 'json' },
]

export interface ReportItem {
  id: string
  task_id: string
  format: ReportFormat
  size: number
  created_at: string
  analysis_period: string
  task_status: string
  security: SecuritySummary
}

export const reportsKey = ['reports'] as const
export const reportHtmlKey = (taskId: string) => ['report-html', taskId] as const

export const listReports = () => api.get<{ items: ReportItem[] }>('/reports')

const reportPath = (taskId: string, format: ReportFormat) =>
  `/research/${encodeURIComponent(taskId)}/report?format=${format}`

/** Fetch a report (generating and caching it on first request). */
export const getReportBlob = (taskId: string, format: ReportFormat) =>
  api.get<Blob>(reportPath(taskId, format), { responseType: 'blob', headers: { Accept: '*/*' } })

export async function getReportHtml(taskId: string): Promise<string> {
  return (await getReportBlob(taskId, 'html')).text()
}

/** Save a report through a temporary object URL (the API needs the Bearer header). */
export async function downloadReport(
  taskId: string,
  format: ReportFormat,
  symbol: string,
): Promise<void> {
  const blob = await getReportBlob(taskId, format)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `stocksage-${symbol}-${taskId.slice(0, 8)}.${format}`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
