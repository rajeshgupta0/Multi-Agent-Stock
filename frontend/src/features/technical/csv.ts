import type { ChartData } from '@/api/agents'

function cell(v: string | number | null | undefined): string {
  if (v === null || v === undefined) return ''
  const s = String(v)
  return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s
}

/** Indicator values as CSV: one row per date, one column per series (empty = not available). */
export function indicatorCsv(chart: ChartData): string {
  const keys = Object.keys(chart.series)
  const header = ['date', ...keys.map((k) => (chart.units[k] ? `${k} (${chart.units[k]})` : k))]
  const rows = chart.dates.map((d, i) => [d, ...keys.map((k) => chart.series[k]?.[i] ?? null)])
  return [header, ...rows].map((r) => r.map(cell).join(',')).join('\n') + '\n'
}

export function downloadText(filename: string, text: string, mime = 'text/csv'): void {
  const blob = new Blob([text], { type: `${mime};charset=utf-8` })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
