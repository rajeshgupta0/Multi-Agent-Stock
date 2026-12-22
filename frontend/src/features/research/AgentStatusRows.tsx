import { Badge, type BadgeTone } from '@/components/ui/Badge'
import { Spinner } from '@/components/ui/Button'
import type {
  AgentStatus,
  AgentStatusInfo,
  StageStatus,
  SupervisorAgent,
  TaskStatus,
} from '@/types/api'

import { ANALYSIS_LABEL, formatDuration } from './labels'

const TONE: Record<AgentStatus, BadgeTone> = {
  pending: 'neutral',
  running: 'info',
  retrying: 'warning',
  completed: 'success',
  failed: 'danger',
  unavailable: 'danger',
  skipped: 'neutral',
}
const LABEL: Record<AgentStatus, string> = {
  pending: 'Pending',
  running: 'Running',
  retrying: 'Retrying',
  completed: 'Completed',
  failed: 'Failed',
  unavailable: 'Unavailable',
  skipped: 'Skipped',
}
const STEP_LABEL: Record<string, string> = {
  queued: 'Waiting to start',
  collect_data: 'Collecting and checking market data',
  understand_request: 'Identifying the company',
  validate_results: 'Checking the agents’ results',
  retry_failed_agents: 'Retrying agents that failed',
  mark_unavailable: 'Recording unavailable agents',
  risk_analysis: 'Analysing risk',
  identify_conflicts: 'Comparing the agents’ findings',
  prepare_consolidated_output: 'Putting the results together',
  generate_report: 'Writing the report',
}

function note(a: AgentStatusInfo): string | null {
  switch (a.status) {
    case 'unavailable':
      return a.last_error_message ?? a.detail ?? 'no reason was recorded'
    case 'failed': // between attempts: the other agents finish before the retry starts
      return a.last_error_message
    case 'retrying':
      return a.last_error_message && `Previous attempt: ${a.last_error_message}`
    case 'completed':
      return a.detail && `Some data was missing: ${a.detail}`
    case 'skipped':
      return a.detail ?? 'not requested'
    default:
      return null
  }
}

function AgentRow({ agent: a }: { agent: AgentStatusInfo }) {
  const text = note(a)
  return (
    <li
      data-testid={`agent-${a.name}`}
      className="flex flex-col gap-1 px-3 py-2 sm:flex-row sm:items-center sm:gap-3"
    >
      <span className="w-52 shrink-0 text-sm font-medium">{ANALYSIS_LABEL[a.name]}</span>
      <span className="flex shrink-0 items-center gap-2">
        <Badge tone={TONE[a.status]}>
          {a.status === 'running' && <Spinner />}
          {LABEL[a.status]}
          {a.status === 'retrying' &&
            `, attempt ${Math.min(a.retry_count + 1, a.max_attempts)} of ${a.max_attempts}`}
        </Badge>
        {a.duration_ms !== null && a.status !== 'skipped' && (
          <span className="text-xs tabular-nums text-slate-600 dark:text-slate-400">
            {formatDuration(a.duration_ms)}
          </span>
        )}
      </span>
      {text && (
        <span
          className={`min-w-0 text-xs ${
            TONE[a.status] === 'danger'
              ? 'text-red-800 dark:text-red-200'
              : 'text-slate-600 dark:text-slate-400'
          }`}
        >
          {text}
        </span>
      )}
    </li>
  )
}

const REPORT_LABEL: Partial<Record<StageStatus, [string, BadgeTone]>> = {
  pending: ['Pending', 'neutral'],
  running: ['Writing', 'info'],
  completed: ['Completed', 'success'],
  partial: ['Partial', 'warning'],
  failed: ['Failed', 'danger'],
  skipped: ['Not created', 'neutral'],
}

function ReportRow({ report }: { report: TaskStatus['report'] }) {
  const [label, tone] = REPORT_LABEL[report.status] ?? ['Not created', 'neutral']
  return (
    <li
      data-testid="report-status"
      className="flex flex-col gap-1 px-3 py-2 sm:flex-row sm:items-center sm:gap-3"
    >
      <span className="w-52 shrink-0 text-sm font-medium">Report</span>
      <Badge tone={tone}>
        {report.status === 'running' && <Spinner />}
        {label}
      </Badge>
      {report.detail && (
        <span className="text-xs text-slate-600 dark:text-slate-400">{report.detail}</span>
      )}
    </li>
  )
}

export function AgentStatusRows({ status }: { status: TaskStatus }) {
  return (
    <div>
      <ul
        aria-label="Agent status"
        className="divide-y divide-slate-200 rounded-lg border border-slate-200 dark:divide-slate-800 dark:border-slate-800"
      >
        {status.agents.map((a) => (
          <AgentRow key={a.name} agent={a} />
        ))}
        <ReportRow report={status.report} />
      </ul>
      {status.current_step && (
        <p
          role="status"
          data-testid="current-step"
          className="mt-2 text-sm text-slate-700 dark:text-slate-300"
        >
          {STEP_LABEL[status.current_step] ?? 'Working'}…
        </p>
      )}
    </div>
  )
}

const BANNER = {
  completed:
    'border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-100',
  partial:
    'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100',
  failed:
    'border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-100',
}

/** The outcome of a finished run. Partial always names what is missing and why. */
export function StatusBanner({ status }: { status: TaskStatus }) {
  const s = status.overall_status
  if (s !== 'completed' && s !== 'partial' && s !== 'failed') return null
  const lost = status.agents.filter((a) => a.status === 'unavailable')
  return (
    <div
      data-testid="status-banner"
      role={s === 'failed' ? 'alert' : 'status'}
      className={`rounded-lg border p-3 text-sm ${BANNER[s]}`}
    >
      {s === 'completed' && (
        <p>
          <strong>Completed.</strong> Every requested analysis and the report are available.
        </p>
      )}
      {s === 'failed' && (
        <p>
          <strong>Failed.</strong> {status.error ?? 'No analysis could be completed.'}
        </p>
      )}
      {s === 'partial' && (
        <>
          <strong>Partial.</strong>{' '}
          {lost.map((a) => {
            const n = a.retry_count + 1
            const reason = a.last_error_message ?? a.detail ?? 'no reason was recorded'
            return (
              <span key={a.name}>
                {ANALYSIS_LABEL[a.name]} unavailable: {reason} after {n}{' '}
                {n === 1 ? 'attempt' : 'attempts'}.{' '}
              </span>
            )
          })}
          {status.report.status === 'failed' &&
            `The report could not be generated: ${status.report.detail ?? 'no reason was recorded'}. `}
          Other results are shown.
        </>
      )}
    </div>
  )
}

const SHORT: Record<SupervisorAgent, string> = {
  fundamental: 'Fund',
  technical: 'Tech',
  news: 'News',
  risk: 'Risk',
}

export function AgentMiniBadges({ status }: { status: Record<SupervisorAgent, AgentStatus> }) {
  return (
    <ul aria-label="Agents" className="flex flex-wrap gap-1">
      {(Object.keys(SHORT) as SupervisorAgent[]).map((a) => (
        <li key={a}>
          <Badge tone={TONE[status[a]]} title={`${ANALYSIS_LABEL[a]}: ${LABEL[status[a]]}`}>
            <span aria-hidden="true">{SHORT[a]}</span>
            <span className="sr-only">
              {ANALYSIS_LABEL[a]}: {LABEL[status[a]]}
            </span>
          </Badge>
        </li>
      ))}
    </ul>
  )
}
