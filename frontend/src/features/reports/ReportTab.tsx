import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import { getResearchPage, researchKey } from '@/api/userData'
import { Alert } from '@/components/ui/Alert'
import { Spinner } from '@/components/ui/Button'
import { StartResearchButton } from '@/features/research/StartResearchButton'
import { formatDateTime } from '@/lib/format'
import { serverErrorMessage } from '@/lib/errors'

import { MissingReport, ReportViewer } from './ReportViewer'

const READY = new Set(['completed', 'partial'])

/** Stock page "Report" tab: the report of the latest finished research run for this stock. */
export function ReportTab({ exchange, symbol }: { exchange: string; symbol: string }) {
  const params = { page: 1, size: 50, symbol }
  const tasks = useQuery({ queryKey: researchKey(params), queryFn: () => getResearchPage(params) })

  if (tasks.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
        <Spinner /> Looking for research runs…
      </p>
    )
  }
  if (tasks.isError) {
    return (
      <Alert kind="error">{serverErrorMessage(tasks.error, 'Could not load research runs.')}</Alert>
    )
  }
  const mine = tasks.data.items.filter(
    (t) => t.security.exchange === exchange && t.security.symbol === symbol,
  )
  const latest = mine.find((t) => READY.has(t.status))
  const running = mine.find((t) => t.status === 'queued' || t.status === 'running')

  if (!latest) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
        <p className="font-medium">No report yet for {symbol}.</p>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          A report is generated from a completed research run.
        </p>
        <div className="mt-4 flex justify-center">
          {running ? (
            <Link
              className="text-brand-700 underline dark:text-brand-50"
              to={`/research/${running.task_id}`}
            >
              View the research run in progress
            </Link>
          ) : (
            <StartResearchButton exchange={exchange} symbol={symbol} />
          )}
        </div>
      </div>
    )
  }
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600 dark:text-slate-400">
        From the research run of{' '}
        <Link
          className="text-brand-700 underline dark:text-brand-50"
          to={`/research/${latest.task_id}`}
        >
          {formatDateTime(latest.completed_at ?? latest.created_at)}
        </Link>{' '}
        ({latest.analysis_period}, {latest.status}).
      </p>
      {latest.report && latest.report.status !== 'failed' ? (
        <ReportViewer reportId={latest.report.report_id} />
      ) : (
        <MissingReport taskId={latest.task_id} reason={latest.report?.error ?? null} />
      )}
    </div>
  )
}
