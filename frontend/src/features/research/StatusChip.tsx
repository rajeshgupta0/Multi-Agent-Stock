import type { ResearchStatus } from '@/types/api'

import { STATUS_LABEL } from './labels'

const STYLE: Record<ResearchStatus, string> = {
  queued: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
  running: 'bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-200',
  completed: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200',
  partial: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200',
  failed: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200',
}

const HELP: Record<ResearchStatus, string> = {
  queued: 'The task was created and is waiting to start',
  running: 'The agents are working or the report is being written',
  completed: 'The analyses and the report are finished',
  partial: 'Some parts are not available; everything else is shown',
  failed: 'The research could not be completed',
}

export function StatusChip({ status }: { status: ResearchStatus }) {
  return (
    <span
      title={HELP[status]}
      className={`inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${STYLE[status]}`}
    >
      {STATUS_LABEL[status]}
    </span>
  )
}
