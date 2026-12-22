import { Badge, type BadgeTone } from '@/components/ui/Badge'
import type { SupervisorAgent } from '@/types/api'

import { SHORT_AGENT_LABEL } from './labels'

type ConflictType = 'divergent_signals' | 'contradiction' | 'data_conflict'

const LABEL: Record<ConflictType, string> = {
  divergent_signals: 'Divergent signals',
  contradiction: 'Contradiction',
  data_conflict: 'Data conflict',
}
const TONE: Record<ConflictType, BadgeTone> = {
  divergent_signals: 'info',
  contradiction: 'danger',
  data_conflict: 'warning',
}

export interface ConflictView {
  key: string
  type: ConflictType
  sides: { agent: SupervisorAgent; statement: string }[]
  why: string
}

/** Every side next to the others. No side is marked as right. */
export function ConflictList({ items }: { items: ConflictView[] }) {
  if (items.length === 0) {
    return <p className="text-sm text-slate-600 dark:text-slate-400">No conflicts were detected.</p>
  }
  return (
    <ul className="space-y-3" data-testid="conflicts">
      {items.map((c) => (
        <li key={c.key} className="rounded-md border border-slate-200 p-3 dark:border-slate-800">
          <Badge tone={TONE[c.type]}>{LABEL[c.type]}</Badge>
          <ul className="mt-1.5 grid gap-2 sm:grid-cols-2">
            {c.sides.map((side, i) => (
              <li key={i} className="rounded bg-slate-50 p-2 text-sm dark:bg-slate-800/50">
                {side.statement}{' '}
                <span className="text-xs text-slate-600 dark:text-slate-400">
                  ({SHORT_AGENT_LABEL[side.agent]})
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-1.5 text-xs text-slate-600 dark:text-slate-400">
            <span className="font-medium">Why it needs attention:</span> {c.why}
          </p>
        </li>
      ))}
    </ul>
  )
}
