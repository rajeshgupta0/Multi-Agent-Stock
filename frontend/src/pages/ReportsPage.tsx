import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import { listReports, reportsKey } from '@/api/reports'
import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { Badge } from '@/components/ui/Badge'
import { ErrorState } from '@/components/ui/ErrorState'
import { Skeleton } from '@/components/ui/Skeleton'
import { DownloadButtons } from '@/features/reports/DownloadButtons'
import { MissingReport } from '@/features/reports/ReportViewer'
import { formatDateTime } from '@/lib/format'

export function ReportsPage() {
  const reports = useQuery({ queryKey: reportsKey, queryFn: listReports })
  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports"
        description="The latest report of each of your research runs. Every report lists its sources with their retrieval times."
      />
      {reports.isPending ? (
        <Skeleton className="h-40 w-full" label="Loading reports" />
      ) : reports.isError ? (
        <ErrorState
          error={reports.error}
          fallback="Could not load your reports."
          onRetry={() => void reports.refetch()}
        />
      ) : reports.data.items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
          <p className="font-medium">No reports yet.</p>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Every research run ends with a report.{' '}
            <Link className="text-brand-700 underline dark:text-brand-50" to="/workspace">
              Search for a company to start one
            </Link>
          </p>
        </div>
      ) : (
        <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900">
          {reports.data.items.map((r) => (
            <li
              key={r.report_id}
              data-testid="report-item"
              className="flex flex-wrap items-center justify-between gap-3 p-4"
            >
              <div>
                <p className="font-medium">
                  {r.security.name}{' '}
                  <span className="text-slate-600 dark:text-slate-400">
                    ({r.security.symbol} · {r.security.exchange})
                  </span>{' '}
                  {r.status === 'partial' && <Badge tone="warning">Partial</Badge>}
                </p>
                <p className="text-sm text-slate-600 dark:text-slate-400">
                  {r.analysis_period} · version {r.version} · {formatDateTime(r.generated_at)}
                </p>
              </div>
              {r.status === 'failed' ? (
                <MissingReport taskId={r.task_id} reason={r.error} />
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  <Link
                    to={`/reports/${r.report_id}`}
                    aria-label={`View report for ${r.security.symbol}`}
                    className="rounded-md bg-brand-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
                  >
                    View
                  </Link>
                  <DownloadButtons
                    taskId={r.task_id}
                    security={r.security}
                    generatedAt={r.generated_at}
                  />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
