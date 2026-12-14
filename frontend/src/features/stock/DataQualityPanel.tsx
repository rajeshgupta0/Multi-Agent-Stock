import type { ValidationReport } from '@/api/market'
import { formatDate } from '@/lib/format'

function scoreColor(score: number): string {
  if (score >= 90) return 'text-emerald-700 dark:text-emerald-400'
  if (score >= 50) return 'text-amber-700 dark:text-amber-400'
  return 'text-red-700 dark:text-red-400'
}

export function DataQualityPanel({ report }: { report: ValidationReport }) {
  const missingRows = Object.values(report.missing).reduce((n, dates) => n + dates.length, 0)
  const stats: [string, number][] = [
    ['Rows received', report.total_rows],
    ['Valid rows', report.valid_rows],
    ['Duplicate dates', report.duplicates.length],
    ['Missing values', missingRows],
    ['Inconsistent rows', new Set(report.inconsistent.map((i) => i.date)).size],
    ['Gaps > 5 trading days', report.gaps.length],
    ['Extreme moves (> 40%)', report.extreme_moves.length],
  ]
  return (
    <div className="space-y-4">
      <div className="flex items-baseline gap-3">
        <p className={`text-4xl font-bold tabular-nums ${scoreColor(report.quality_score)}`}>
          {report.quality_score}
        </p>
        <div>
          <p className="text-sm font-medium">Quality score (0–100)</p>
          <p className="text-xs text-slate-600 dark:text-slate-400">
            {report.is_usable.usable ? 'Usable' : 'Not usable'}: {report.is_usable.reason}
          </p>
        </div>
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
        {stats.map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-slate-600 dark:text-slate-400">{label}</dt>
            <dd className="font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {report.gaps.length > 0 && (
        <div>
          <p className="text-xs font-medium text-slate-600 dark:text-slate-300">
            Gaps (no bars invented)
          </p>
          <ul className="mt-1 list-disc pl-5 text-xs text-slate-600 dark:text-slate-400">
            {report.gaps.map((g) => (
              <li key={g.start}>
                {formatDate(g.start)} → {formatDate(g.end)}: {g.missing_business_days} business days
                without data
              </li>
            ))}
          </ul>
        </div>
      )}
      {report.extreme_moves.length > 0 && (
        <p className="text-xs text-slate-600 dark:text-slate-400">
          Extreme moves on {report.extreme_moves.map((m) => formatDate(m.date)).join(', ')} are
          flagged for review (possible split or data error).
        </p>
      )}
    </div>
  )
}
