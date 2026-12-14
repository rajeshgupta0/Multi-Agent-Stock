import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { ApiError } from '@/api/client'
import {
  rerunResearch,
  TERMINAL_STATUSES,
  type ResearchTaskDetail,
  type ThemedFinding,
} from '@/api/research'
import { deleteResearchTask } from '@/api/userData'
import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { Alert } from '@/components/ui/Alert'
import { Button, Spinner } from '@/components/ui/Button'
import { Card } from '@/features/stock/common'
import { EXCHANGE_LABEL, formatDateTime } from '@/lib/format'
import { stockPath } from '@/lib/paths'
import { toast } from '@/store/toast'
import type { StageName, StageProgress, StageStatus } from '@/types/api'

import { StatusChip } from './StatusChip'
import { AGENT_LABEL, AGENT_TAB } from './labels'
import { useResearchTask } from './useResearchTask'

const DISCLAIMER = 'For research and educational purposes only. Not investment advice.'

const STAGE_LABEL: Record<StageName, string> = {
  data: 'Data',
  fundamental: 'Fundamental',
  technical: 'Technical',
  news_sentiment: 'News',
  risk: 'Risk',
  synthesis: 'Synthesis',
}
const STAGE_STYLE: Record<StageStatus, string> = {
  pending: 'border-slate-200 bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400',
  running:
    'border-sky-400 bg-sky-50 text-sky-900 dark:border-sky-700 dark:bg-sky-950 dark:text-sky-100',
  completed:
    'border-emerald-400 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-100',
  partial:
    'border-amber-400 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100',
  failed:
    'border-red-400 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-100',
  timeout:
    'border-red-400 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-100',
  skipped:
    'border-dashed border-slate-300 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-900/50 dark:text-slate-400',
}
const STATUS_TEXT: Record<StageStatus, string> = {
  pending: 'Waiting',
  running: 'Running…',
  completed: 'Done',
  partial: 'Done with gaps',
  failed: 'Failed',
  timeout: 'Timed out',
  skipped: 'Skipped',
}

function duration(ms: number | null): string {
  if (ms === null) return ''
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

function Stage({ name, stage }: { name: StageName; stage: StageProgress | undefined }) {
  const status: StageStatus = stage?.status ?? 'pending'
  return (
    <li
      data-testid={`stage-${name}`}
      className={`min-w-[8rem] rounded-lg border px-3 py-2 text-sm ${STAGE_STYLE[status]}`}
    >
      <p className="flex items-center gap-1.5 font-medium">
        {status === 'running' && <Spinner />}
        {STAGE_LABEL[name]}
      </p>
      <p className="text-xs">
        {STATUS_TEXT[status]}
        {stage?.duration_ms != null && ` · ${duration(stage.duration_ms)}`}
      </p>
      {stage?.detail && status !== 'completed' && (
        <p className="mt-0.5 line-clamp-2 text-xs opacity-80" title={stage.detail}>
          {stage.detail}
        </p>
      )}
    </li>
  )
}

export function ProgressStepper({ task }: { task: ResearchTaskDetail }) {
  const stages = task.progress?.stages ?? {}
  const arrow = (
    <span aria-hidden="true" className="self-center text-slate-400">
      →
    </span>
  )
  return (
    <nav aria-label="Research progress">
      <ol className="flex flex-wrap items-stretch gap-2">
        <Stage name="data" stage={stages.data} />
        {arrow}
        <li className="list-none">
          <ol aria-label="Run in parallel" className="flex flex-col gap-2">
            <Stage name="fundamental" stage={stages.fundamental} />
            <Stage name="technical" stage={stages.technical} />
            <Stage name="news_sentiment" stage={stages.news_sentiment} />
          </ol>
        </li>
        {arrow}
        <Stage name="risk" stage={stages.risk} />
        {arrow}
        <Stage name="synthesis" stage={stages.synthesis} />
      </ol>
    </nav>
  )
}

const DIRECTION_STYLE: Record<ThemedFinding['direction'], string> = {
  positive: 'border-l-emerald-500',
  negative: 'border-l-red-500',
  neutral: 'border-l-slate-400',
  mixed: 'border-l-amber-500',
}

function FindingCard({
  f,
  exchange,
  symbol,
}: {
  f: ThemedFinding
  exchange: string
  symbol: string
}) {
  return (
    <li
      data-testid="themed-finding"
      className={`rounded-md border border-l-4 border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900 ${DIRECTION_STYLE[f.direction]}`}
    >
      <p className="text-sm font-medium">{f.title}</p>
      {f.detail && f.detail !== f.title && (
        <p className="mt-0.5 text-sm text-slate-700 dark:text-slate-300">{f.detail}</p>
      )}
      <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
        {f.agents.map((a) => AGENT_LABEL[a]).join(' + ')} · {f.direction} · {f.confidence}{' '}
        confidence
      </p>
      {f.evidence.length > 0 && (
        <ul aria-label="Evidence" className="mt-1.5 flex flex-wrap gap-1.5 text-xs">
          {f.evidence.map((e) => (
            <li key={`${e.agent}:${e.ref}`}>
              {e.kind === 'url' ? (
                <a
                  href={e.ref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="rounded bg-slate-100 px-1.5 py-0.5 underline dark:bg-slate-800"
                >
                  Source ({new URL(e.ref).hostname})
                </a>
              ) : e.kind === 'metric' ? (
                <Link
                  to={stockPath(exchange, symbol, AGENT_TAB[e.agent])}
                  className="rounded bg-slate-100 px-1.5 py-0.5 hover:underline dark:bg-slate-800"
                >
                  {e.ref}:{' '}
                  {e.value === null ? 'Not available' : `${e.value}${e.unit ? ` ${e.unit}` : ''}`}
                </Link>
              ) : (
                <span className="rounded bg-slate-100 px-1.5 py-0.5 dark:bg-slate-800">
                  {e.ref}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

function Results({ task }: { task: ResearchTaskDetail }) {
  const sup = task.supervisor_output
  const { exchange, symbol } = task.security
  if (!sup) return null
  return (
    <>
      <Card title="Executive summary">
        <p className="text-sm leading-relaxed" data-testid="executive-summary">
          {sup.executive_summary}
        </p>
        <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
          {sup.summary_method === 'llm'
            ? 'Written by the AI model from the merged findings only (numbers checked).'
            : 'Assembled from the merged findings (no AI model used).'}
        </p>
      </Card>

      {sup.coverage && (
        <Card title="Agent coverage">
          <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4" data-testid="coverage">
            {sup.coverage.agents
              .filter((a) => a.requested)
              .map((a) => (
                <li
                  key={a.agent}
                  className="rounded-md border border-slate-200 p-2 text-sm dark:border-slate-800"
                >
                  <Link
                    to={stockPath(exchange, symbol, AGENT_TAB[a.agent])}
                    className="font-medium hover:underline"
                  >
                    {AGENT_LABEL[a.agent]}
                  </Link>
                  <p className="text-xs text-slate-600 dark:text-slate-400">
                    {a.status}
                    {a.duration_ms != null && ` · ${duration(a.duration_ms)}`}
                  </p>
                  {a.error && <p className="text-xs text-red-700 dark:text-red-300">{a.error}</p>}
                </li>
              ))}
          </ul>
        </Card>
      )}

      {sup.themes.map((t) => (
        <Card key={t.theme} title={t.label}>
          {t.findings.length === 0 ? (
            <p className="text-sm text-slate-600 dark:text-slate-400">
              {t.available
                ? 'No findings for this theme.'
                : `Not available: ${t.reason ?? 'agent failed'}`}
            </p>
          ) : (
            <ul className="space-y-2">
              {t.findings.map((f) => (
                <FindingCard key={f.id} f={f} exchange={exchange} symbol={symbol} />
              ))}
            </ul>
          )}
        </Card>
      ))}

      <Card title="Conflicting signals">
        {sup.cross_agent_conflicts.length === 0 && sup.news_conflicts.length === 0 ? (
          <p className="text-sm text-slate-600 dark:text-slate-400">No conflicts were detected.</p>
        ) : (
          <div className="space-y-4">
            {sup.cross_agent_conflicts.length > 0 && (
              <table className="w-full text-left text-sm" data-testid="cross-conflicts">
                <thead>
                  <tr className="text-xs text-slate-600 dark:text-slate-400">
                    <th scope="col" className="w-1/2 py-1 pr-3">
                      Finding A (agent)
                    </th>
                    <th scope="col" className="w-1/2 py-1">
                      Finding B (agent)
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {sup.cross_agent_conflicts.map((c) => (
                    <tr
                      key={c.rule_id}
                      className="border-t border-slate-100 align-top dark:border-slate-800"
                    >
                      <td className="py-2 pr-3">
                        {c.finding_a.statement}{' '}
                        <span className="text-xs text-slate-600 dark:text-slate-400">({c.finding_a.agent})</span>
                      </td>
                      <td className="py-2">
                        {c.finding_b.statement}{' '}
                        <span className="text-xs text-slate-600 dark:text-slate-400">({c.finding_b.agent})</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {sup.news_conflicts.map((c) => (
              <table key={`${c.cluster_id}-${c.field}`} className="w-full text-left text-sm">
                <caption className="text-left text-xs text-slate-600 dark:text-slate-400">
                  {c.field} — “{c.event_title}”
                </caption>
                <tbody>
                  {c.values_by_source.map((v) => (
                    <tr
                      key={`${v.url}-${v.value}`}
                      className="border-t border-slate-100 dark:border-slate-800"
                    >
                      <td className="py-1">
                        <a
                          href={v.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="underline"
                        >
                          {v.source}
                        </a>
                      </td>
                      <td className="py-1 font-medium">{v.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ))}
          </div>
        )}
      </Card>
    </>
  )
}

export function ResearchTaskPage() {
  const { taskId = '' } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { data, isPending, isError, error } = useResearchTask(taskId)
  const remove = useMutation({
    mutationFn: () => deleteResearchTask(taskId),
    onSuccess: () => {
      toast.success('Research task deleted')
      void queryClient.invalidateQueries({ queryKey: ['research'] })
      navigate('/research', { replace: true })
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Could not delete the task'),
  })
  const rerun = useMutation({
    mutationFn: () => rerunResearch(taskId),
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: ['research'] })
      navigate(`/research/${res.task_id}`)
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Could not re-run the task'),
  })

  if (isPending) return <Spinner label="Loading research task" />
  if (isError) {
    return (
      <div className="space-y-4">
        <Alert>
          {error instanceof ApiError && error.status === 404
            ? 'This research task was not found.'
            : 'Could not load this research task.'}
        </Alert>
        <Link
          to="/research"
          className="font-medium text-brand-700 hover:underline dark:text-brand-50"
        >
          Back to Research History
        </Link>
      </div>
    )
  }

  const done = TERMINAL_STATUSES.has(data.status)
  const sec = data.security
  return (
    <div className="space-y-6">
      <Link
        to="/research"
        className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-50"
      >
        ← Research History
      </Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageHeader
          title={`${sec.symbol} research`}
          description={`${sec.name} · ${EXCHANGE_LABEL[sec.exchange]} · ${sec.currency} · period ${data.analysis_period}`}
        />
        <div className="flex items-center gap-2" aria-live="polite">
          <StatusChip status={data.status} />
          {done && data.coverage && (
            <span className="text-xs text-slate-600 dark:text-slate-400">
              {data.coverage.succeeded.length} of{' '}
              {data.coverage.succeeded.length + data.coverage.failed.length} agents
            </span>
          )}
        </div>
      </div>

      <Card title="Progress">
        <ProgressStepper task={data} />
        <p className="mt-3 text-xs text-slate-600 dark:text-slate-400">
          Created {formatDateTime(data.created_at)}
          {data.started_at && <> · started {formatDateTime(data.started_at)}</>}
          {data.completed_at && <> · finished {formatDateTime(data.completed_at)}</>}
          {data.rerun_of && (
            <>
              {' '}
              · re-run of{' '}
              <Link to={`/research/${data.rerun_of}`} className="underline">
                an earlier task
              </Link>
            </>
          )}
        </p>
      </Card>

      {data.error && (
        <Alert kind={data.status === 'partial' ? 'info' : 'error'}>{data.error}</Alert>
      )}
      {done && <Results task={data} />}

      <div className="flex flex-wrap gap-2">
        {done && (
          <Link
            to={`/reports?task=${data.task_id}`}
            className="inline-flex items-center rounded-md bg-brand-700 px-4 py-2 text-sm font-medium text-white hover:bg-brand-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
          >
            Open report
          </Link>
        )}
        <Link
          to={stockPath(sec.exchange, sec.symbol)}
          className="inline-flex items-center rounded-md border border-slate-300 px-4 py-2 text-sm font-medium hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          Stock page
        </Link>
        <Button
          variant="secondary"
          disabled={!done}
          loading={rerun.isPending}
          onClick={() => rerun.mutate()}
        >
          Re-run
        </Button>
        <Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>
          Delete task
        </Button>
      </div>
      <p role="note" className="text-xs font-medium text-slate-600 dark:text-slate-400">
        {DISCLAIMER}
      </p>
    </div>
  )
}
