import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { rerunResearch, TERMINAL_STATUSES } from '@/api/research'
import { getResearchPage, researchKey } from '@/api/userData'
import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { Button } from '@/components/ui/Button'
import { ErrorState } from '@/components/ui/ErrorState'
import { Skeleton } from '@/components/ui/Skeleton'
import { inputClass } from '@/components/ui/styles'
import { DownloadButtons } from '@/features/reports/DownloadButtons'
import { EXCHANGE_LABEL, formatDateTime } from '@/lib/format'
import { toast } from '@/store/toast'
import type { Exchange, ResearchStatus, ResearchTask } from '@/types/api'

import { AgentMiniBadges } from './AgentStatusRows'
import { STATUS_LABEL } from './labels'
import { StatusChip } from './StatusChip'

const PAGE_SIZE = 20
const COLUMNS = ['Company', 'Market', 'Research date', 'Status', 'Report', 'Actions']

function Row({
  task: t,
  rerunning,
  onRerun,
}: {
  task: ResearchTask
  rerunning: boolean
  onRerun: () => void
}) {
  const { symbol, name, exchange } = t.security
  const report = t.report && t.report.status !== 'failed' ? t.report : null
  return (
    <tr data-testid="history-item" className="align-top">
      <th scope="row" className="px-3 py-3 text-left font-normal">
        <Link to={`/research/${t.task_id}`} className="font-medium hover:underline">
          {name} ({symbol})
        </Link>
        <p className="text-xs text-slate-600 dark:text-slate-400">Period {t.analysis_period}</p>
      </th>
      <td className="px-3 py-3">{EXCHANGE_LABEL[exchange]}</td>
      <td className="px-3 py-3">{formatDateTime(t.created_at)}</td>
      <td className="space-y-1.5 px-3 py-3">
        <StatusChip status={t.status} />
        {t.agent_status && <AgentMiniBadges status={t.agent_status} />}
      </td>
      <td className="space-y-1.5 px-3 py-3">
        {report ? (
          <>
            <Link
              to={`/reports/${report.report_id}`}
              className="font-medium text-brand-700 underline dark:text-brand-50"
              aria-label={`Open report for ${symbol}`}
            >
              Open report
            </Link>
            <DownloadButtons
              taskId={t.task_id}
              security={t.security}
              generatedAt={report.generated_at}
              compact
            />
          </>
        ) : (
          <span className="text-slate-600 dark:text-slate-400">
            {TERMINAL_STATUSES.has(t.status) ? 'Not available' : 'Not ready yet'}
          </span>
        )}
      </td>
      <td className="px-3 py-3">
        <Button
          variant="secondary"
          className="px-2 py-1 text-xs"
          disabled={!TERMINAL_STATUSES.has(t.status)}
          loading={rerunning}
          onClick={onRerun}
          aria-label={`Re-run research for ${symbol}`}
        >
          Re-run
        </Button>
      </td>
    </tr>
  )
}

export function ResearchHistoryPage() {
  const [input, setInput] = useState('')
  const [q, setQ] = useState('')
  const [status, setStatus] = useState<ResearchStatus | ''>('')
  const [exchange, setExchange] = useState<Exchange | ''>('')
  const [page, setPage] = useState(1)
  const id = useId()

  // Debounce the search text.
  useEffect(() => {
    const t = setTimeout(() => {
      setQ(input.trim())
      setPage(1)
    }, 300)
    return () => clearTimeout(t)
  }, [input])

  const params = { page, size: PAGE_SIZE, q, status, exchange }
  const { data, isPending, isError, error, isFetching, refetch } = useQuery({
    queryKey: researchKey(params),
    queryFn: () => getResearchPage(params),
    placeholderData: keepPreviousData,
  })
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1
  const filtered = Boolean(q || status || exchange)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const rerun = useMutation({
    mutationFn: (taskId: string) => rerunResearch(taskId),
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: ['research'] })
      navigate(`/research/${res.task_id}`)
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Could not re-run the task'),
  })

  return (
    <div>
      <PageHeader title="Research History" description="Research tasks you have run." />
      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <div>
          <label htmlFor={`${id}-q`} className="mb-1 block text-sm font-medium">
            Company or ticker
          </label>
          <input
            id={`${id}-q`}
            type="search"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="e.g. Infosys or INFY"
            className={inputClass(false)}
            maxLength={64}
          />
        </div>
        <div>
          <label htmlFor={`${id}-status`} className="mb-1 block text-sm font-medium">
            Status
          </label>
          <select
            id={`${id}-status`}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as ResearchStatus | '')
              setPage(1)
            }}
            className={inputClass(false)}
          >
            <option value="">All</option>
            {Object.entries(STATUS_LABEL).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-market`} className="mb-1 block text-sm font-medium">
            Market
          </label>
          <select
            id={`${id}-market`}
            value={exchange}
            onChange={(e) => {
              setExchange(e.target.value as Exchange | '')
              setPage(1)
            }}
            className={inputClass(false)}
          >
            <option value="">All</option>
            {Object.entries(EXCHANGE_LABEL).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </div>
      </div>

      {isPending && <Skeleton className="h-64 w-full" label="Loading research history" />}
      {isError && (
        <ErrorState
          error={error}
          fallback="Could not load research history."
          onRetry={() => void refetch()}
        />
      )}

      {data && data.items.length === 0 && (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
          <p className="font-medium">
            {filtered ? 'No research matches these filters.' : 'No research yet.'}
          </p>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Research you run will be saved here.
          </p>
        </div>
      )}

      {data && data.items.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
            <table aria-busy={isFetching} className="min-w-full text-sm">
              <caption className="sr-only">Your research tasks, newest first</caption>
              <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-600 dark:bg-slate-800/60 dark:text-slate-400">
                <tr>
                  {COLUMNS.map((c) => (
                    <th key={c} scope="col" className="px-3 py-2">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {data.items.map((t) => (
                  <Row
                    key={t.task_id}
                    task={t}
                    rerunning={rerun.isPending && rerun.variables === t.task_id}
                    onRerun={() => rerun.mutate(t.task_id)}
                  />
                ))}
              </tbody>
            </table>
          </div>
          <nav aria-label="Pagination" className="mt-4 flex items-center justify-between text-sm">
            <Button variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              Previous
            </Button>
            <span>
              Page {data.page} of {pages} · {data.total} total
            </span>
            <Button
              variant="secondary"
              disabled={page >= pages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </Button>
          </nav>
        </>
      )}
    </div>
  )
}
