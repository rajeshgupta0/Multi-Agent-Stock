import { useId } from 'react'

import type { TechnicalOutput } from '@/api/agents'
import { formatDate } from '@/lib/format'

import { buildCards, type CardSpec } from './cards'

export function IndicatorCard({ card }: { card: CardSpec }) {
  const tipId = useId()
  const insufficient = !card.metric || card.metric.status !== 'ok' || card.value === ''
  return (
    <div
      data-testid={`indicator-${card.key}`}
      className={`rounded-lg border p-3 ${
        insufficient
          ? 'border-dashed border-slate-300 bg-slate-50 dark:border-slate-700 dark:bg-slate-900/50'
          : 'border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-600 dark:text-slate-400">{card.title}</p>
        <span className="group relative">
          <button
            type="button"
            aria-label={`How ${card.title} is calculated`}
            aria-describedby={tipId}
            className="flex h-5 w-5 items-center justify-center rounded-full border border-slate-300 text-[10px] font-bold text-slate-600 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:border-slate-600 dark:hover:bg-slate-800 dark:text-slate-400"
          >
            i
          </button>
          <span
            id={tipId}
            role="tooltip"
            className="pointer-events-none absolute right-0 top-6 z-20 hidden w-64 rounded-md bg-slate-900 p-2 text-xs text-white shadow-lg group-focus-within:block group-hover:block dark:bg-slate-700"
          >
            {card.formula}
            {card.period && <> · Period: {card.period}</>}
          </span>
        </span>
      </div>
      {insufficient ? (
        <div className="mt-1">
          <p className="text-sm font-semibold text-slate-600 dark:text-slate-300">
            Insufficient data
          </p>
          <p className="text-xs text-slate-600 dark:text-slate-400">
            {card.metric?.reason ?? 'Not enough valid closes for this indicator.'}
          </p>
        </div>
      ) : (
        <div className="mt-1">
          <p className="text-xl font-bold tabular-nums">{card.value}</p>
          <p className="text-sm text-slate-700 dark:text-slate-300">
            {card.title.startsWith('RSI') ? `RSI ${card.value} · ${card.status}` : card.status}
          </p>
          {card.date && (
            <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">As of {formatDate(card.date)}</p>
          )}
        </div>
      )}
    </div>
  )
}

export function IndicatorCards({ output }: { output: TechnicalOutput }) {
  const cards = buildCards(output)
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {cards.map((c) => (
        <IndicatorCard key={c.key} card={c} />
      ))}
    </div>
  )
}
