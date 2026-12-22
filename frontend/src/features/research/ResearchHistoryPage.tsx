import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { rerunResearch, TERMINAL_STATUSES } from '@/api/research'
import { getResearchPage, researchKey } from '@/api/userData'
import { toast } from '@/store/toast'
import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { Alert } from '@/components/ui/Alert'
import { Button, Spinner } from '@/components/ui/Button'
import { inputClass } from '@/components/ui/styles'
import { EXCHANGE_LABEL, formatDateTime } from '@/lib/format'

import { AgentMiniBadges } from './AgentStatusRows'
import { StatusChip } from './StatusChip'

const PAGE_SIZE = 20

export function ResearchHistoryPage() {
  const [symbolInput, setSymbolInput] = useState('')
  const [symbol, setSymbol] = useState('')
  const [page, setPage] = useState(1)
  const filterId = useId()

  // Debounce the symbol filter.
  useEffect(() => {
    const t = setTimeout(() => {
      setSymbol(symbolInput.trim().toUpperCase())
      setPage(1)
    }, 300)
    return () => clearTimeout(t)
  }, [symbolInput])

  const params = { page, size: PAGE_SIZE, symbol }
  const { data, isPending, isError, error, isFetching } = useQuery({
    queryKey: researchKey(params),
    queryFn: () => getResearchPage(params),
    placeholderData: keepPreviousData,
  })
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1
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
      <div className="mb-4 max-w-xs">
        <label htmlFor={filterId} className="mb-1 block text-sm font-medium">
          Filter by symbol
        </label>
        <input
          id={filterId}
          type="search"
          value={symbolInput}
          onChange={(e) => setSymbolInput(e.target.value)}
          placeholder="e.g. INFY"
          className={inputClass(false)}
          maxLength={32}
        />
      </div>

      {isPending && <Spinner label="Loading research history" />}
      {isError && (
        <Alert>
          {error instanceof ApiError ? error.message : 'Could not load research history.'}
        </Alert>
      )}

      {data && data.items.length === 0 && (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
          <p className="font-medium">
            {symbol ? `No research found for ${symbol}.` : 'No research yet.'}
          </p>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Research you run will be saved here.
          </p>
        </div>
      )}

      {data && data.items.length > 0 && (
        <>
          <ul
            aria-busy={isFetching}
            className="divide-y divide-slate-200 overflow-hidden rounded-lg border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900"
          >
            {data.items.map((task) => (
              <li
                key={task.task_id}
                data-testid="history-item"
                className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
              >
                <Link
                  to={`/research/${task.task_id}`}
                  className="min-w-0 rounded hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                >
                  <p className="font-medium">
                    {task.security.symbol}{' '}
                    <span className="text-sm font-normal text-slate-600 dark:text-slate-400">
                      {EXCHANGE_LABEL[task.security.exchange]} · {task.security.name}
                    </span>
                  </p>
                  <p className="text-sm text-slate-600 dark:text-slate-400">
                    Period {task.analysis_period} · {formatDateTime(task.created_at)}
                  </p>
                </Link>
                <div className="flex shrink-0 flex-wrap items-center gap-3">
                  {task.agent_status && <AgentMiniBadges status={task.agent_status} />}
                  {task.coverage && (
                    <span
                      className="text-xs text-slate-600 dark:text-slate-400"
                      title={
                        task.coverage.failed.length
                          ? `Not available: ${task.coverage.failed.join(', ')}`
                          : 'All agents succeeded'
                      }
                    >
                      Coverage {task.coverage.succeeded.length}/
                      {task.coverage.succeeded.length + task.coverage.failed.length}
                    </span>
                  )}
                  <StatusChip status={task.status} />
                  <Button
                    variant="secondary"
                    className="px-2 py-1 text-xs"
                    disabled={!TERMINAL_STATUSES.has(task.status)}
                    loading={rerun.isPending && rerun.variables === task.task_id}
                    onClick={() => rerun.mutate(task.task_id)}
                    aria-label={`Re-run research for ${task.security.symbol}`}
                  >
                    Re-run
                  </Button>
                </div>
              </li>
            ))}
          </ul>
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
