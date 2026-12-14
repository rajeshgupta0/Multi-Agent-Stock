import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'

import { listReports, reportsKey, type ReportItem } from '@/api/reports'
import { getResearchTask } from '@/api/userData'
import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { Alert } from '@/components/ui/Alert'
import { Button, Spinner } from '@/components/ui/Button'
import { DownloadButtons, ReportViewer } from '@/features/reports/ReportViewer'
import { formatDateTime } from '@/lib/format'
import { serverErrorMessage } from '@/lib/errors'

interface TaskReports {
  taskId: string
  latest: ReportItem
  formats: string[]
}

function group(items: ReportItem[]): TaskReports[] {
  const byTask = new Map<string, TaskReports>()
  for (const item of items) {
    const entry = byTask.get(item.task_id)
    if (entry) entry.formats.push(item.format)
    else byTask.set(item.task_id, { taskId: item.task_id, latest: item, formats: [item.format] })
  }
  return [...byTask.values()]
}

function Preview({ taskId, onClose }: { taskId: string; onClose: () => void }) {
  const task = useQuery({
    queryKey: ['research-task', taskId],
    queryFn: () => getResearchTask(taskId),
  })
  return (
    <section
      aria-labelledby="preview-title"
      className="space-y-3 rounded-xl border border-slate-200 p-4 dark:border-slate-800"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id="preview-title" className="text-lg font-semibold">
          {task.data
            ? `${task.data.security.name} (${task.data.security.symbol})`
            : 'Report preview'}
        </h2>
        <Button variant="ghost" onClick={onClose}>
          Close preview
        </Button>
      </div>
      {task.isError ? (
        <Alert kind="error">{serverErrorMessage(task.error, 'Research task not found.')}</Alert>
      ) : task.data ? (
        <ReportViewer taskId={taskId} symbol={task.data.security.symbol} />
      ) : (
        <Spinner label="Loading" />
      )}
    </section>
  )
}

export function ReportsPage() {
  const [params, setParams] = useSearchParams()
  const selected = params.get('task')
  const reports = useQuery({ queryKey: reportsKey, queryFn: listReports })

  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports"
        description="Research reports generated from your completed research runs. Each report lists every source with its retrieval time."
      />
      {selected ? <Preview taskId={selected} onClose={() => setParams({})} /> : null}

      {reports.isPending ? (
        <Spinner label="Loading reports" />
      ) : reports.isError ? (
        <Alert kind="error">
          {serverErrorMessage(reports.error, 'Could not load your reports.')}
        </Alert>
      ) : reports.data.items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
          <p className="font-medium">No reports yet.</p>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Open a completed research run and choose “Open report” to generate one.{' '}
            <Link className="text-brand-700 underline dark:text-brand-50" to="/research">
              Research history
            </Link>
          </p>
        </div>
      ) : (
        <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 dark:divide-slate-800 dark:border-slate-800">
          {group(reports.data.items).map(({ taskId, latest, formats }) => (
            <li
              key={taskId}
              data-testid="report-item"
              className="flex flex-wrap items-center justify-between gap-3 p-4"
            >
              <div>
                <p className="font-medium">
                  {latest.security.name}{' '}
                  <span className="text-slate-600 dark:text-slate-400">
                    ({latest.security.symbol} · {latest.security.exchange})
                  </span>
                </p>
                <p className="text-sm text-slate-600 dark:text-slate-400">
                  {latest.analysis_period} · run {latest.task_status} · generated{' '}
                  {formatDateTime(latest.created_at)} · formats: {formats.join(', ')}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="primary"
                  className="px-3 py-1.5"
                  onClick={() => setParams({ task: taskId })}
                  aria-label={`Preview report for ${latest.security.symbol}`}
                >
                  Preview
                </Button>
                <DownloadButtons taskId={taskId} symbol={latest.security.symbol} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
