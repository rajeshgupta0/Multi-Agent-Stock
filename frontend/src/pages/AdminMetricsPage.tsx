import { useQuery } from '@tanstack/react-query'

import { getAdminMetrics, type Ratio, type Timing } from '@/api/admin'
import { ApiError } from '@/api/client'
import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { ErrorState } from '@/components/ui/ErrorState'
import { Skeleton } from '@/components/ui/Skeleton'
import { formatDateTime } from '@/lib/format'

import { NotFoundPage } from './NotFoundPage'

const NONE = 'Not measured'
const percent = (v: number | null) => (v === null ? NONE : `${(v * 100).toFixed(1)}%`)
const share = (r: Ratio) => (r.value === null ? NONE : `${percent(r.value)} (${r.part}/${r.total})`)
const seconds = (v: number | null) => (v === null ? NONE : `${v.toFixed(2)} s`)
const range = (t: Timing) => `${seconds(t.median_seconds)} / ${seconds(t.p90_seconds)}`

function Metric({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <dt className="text-sm text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 text-lg font-semibold">{value}</dd>
      {note && <dd className="mt-1 text-xs text-slate-600 dark:text-slate-400">{note}</dd>}
    </div>
  )
}

/** Admins only: the API answers 404 to everyone else, and so does this page. */
export function AdminMetricsPage() {
  const q = useQuery({ queryKey: ['admin', 'metrics'], queryFn: getAdminMetrics, retry: false })
  if (q.error instanceof ApiError && q.error.status === 404) return <NotFoundPage />
  if (q.isPending) return <Skeleton className="h-64 w-full" label="Loading metrics" />
  if (q.isError)
    return (
      <ErrorState
        error={q.error}
        fallback="Could not load the metrics."
        onRetry={() => void q.refetch()}
      />
    )
  const m = q.data
  const statuses = Object.entries(m.tasks_by_status)
  return (
    <div className="space-y-6">
      <PageHeader
        title="Evaluation metrics"
        description={`The newest ${m.max_tasks} finished research runs of all users, computed ${formatDateTime(m.generated_at)}.`}
      />
      <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Metric
          label="Finished runs"
          value={String(statuses.reduce((n, [, c]) => n + c, 0))}
          note={statuses.map(([s, c]) => `${c} ${s}`).join(', ')}
        />
        <Metric label="Agent completion rate" value={share(m.agent_completion)} />
        <Metric label="Response time per run (median / p90)" value={range(m.task_timing)} />
        <Metric
          label="Citation coverage"
          value={percent(m.citation_coverage)}
          note={`Mean of ${m.reports} reports`}
        />
        <Metric label="Report completeness" value={percent(m.report_completeness)} />
        <Metric
          label="Source links that open"
          value={share(m.links_open)}
          note={`${m.links_blocked} refuse automated checks, ${m.links_unchecked} not checked yet`}
        />
        <Metric
          label="AI cost per run"
          value={
            m.cost.cost_usd_per_task === null ? NONE : `$${m.cost.cost_usd_per_task.toFixed(4)}`
          }
          note={m.cost.note}
        />
      </dl>
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Metrics per agent</caption>
          <thead className="bg-slate-50 dark:bg-slate-800">
            <tr>
              {['Agent', 'Completion rate', 'Median / p90'].map((h) => (
                <th key={h} scope="col" className="px-4 py-2 font-semibold">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {m.agents.map((a) => (
              <tr key={a.agent} className="border-t border-slate-200 dark:border-slate-800">
                <th scope="row" className="px-4 py-2 font-medium">
                  {a.agent}
                </th>
                <td className="px-4 py-2">{share(a.completion)}</td>
                <td className="px-4 py-2">{range(a.timing)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Calculation accuracy, error recovery and the citation support check need test runs. They are
        in docs/evaluation-report.md.
      </p>
    </div>
  )
}
