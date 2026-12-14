import type { ReactNode } from 'react'

import type { Provenance } from '@/api/market'
import { Button } from '@/components/ui/Button'
import { formatDate, formatDateTime } from '@/lib/format'

export function Skeleton({ className = '' }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`animate-pulse rounded-md bg-slate-200 dark:bg-slate-800 ${className}`}
    />
  )
}

export function CardSkeleton({ label, lines = 4 }: { label: string; lines?: number }) {
  return (
    <div role="status" aria-label={label} className="space-y-3">
      <Skeleton className="h-5 w-1/3" />
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className="h-4 w-full" />
      ))}
    </div>
  )
}

export function Card({
  title,
  actions,
  children,
  footer,
  id,
}: {
  title: string
  actions?: ReactNode
  children: ReactNode
  footer?: ReactNode
  id?: string
}) {
  const headingId = `${id ?? title.toLowerCase().replace(/\W+/g, '-')}-heading`
  return (
    <section
      aria-labelledby={headingId}
      className="rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3 dark:border-slate-800">
        <h2 id={headingId} className="font-semibold">
          {title}
        </h2>
        {actions}
      </div>
      <div className="p-4">{children}</div>
      {footer}
    </section>
  )
}

export function StaleBadge() {
  return (
    <span
      className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 dark:bg-amber-950 dark:text-amber-200"
      title="This data may be out of date: a newer market close has happened since it was retrieved, or the provider was unavailable."
    >
      Stale data
    </span>
  )
}

/** "Source: <provider> · Retrieved: <local datetime> · Last trading day: <date>" + Refresh. */
export function ProvenanceFooter({
  provenance,
  lastTradingDay,
  extra,
  isStale = false,
  servedFrom,
  onRefresh,
  refreshing = false,
}: {
  provenance: Provenance | null | undefined
  lastTradingDay?: string | null | undefined
  extra?: ReactNode
  isStale?: boolean
  /** 'stale_cache' = providers were unavailable; we show the stored copy, labelled. */
  servedFrom?: string | undefined
  onRefresh?: () => void
  refreshing?: boolean
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-2 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-400">
      {servedFrom === 'stale_cache' && (
        <p
          role="status"
          data-testid="served-from-cache"
          className="w-full rounded-md bg-amber-50 px-2 py-1 font-medium text-amber-900 dark:bg-amber-950 dark:text-amber-100"
        >
          Data providers are unavailable right now. Served from cache, retrieved{' '}
          {formatDateTime(provenance?.retrieved_at)}.
        </p>
      )}
      <p data-testid="provenance">
        Source:{' '}
        {provenance?.source ? (
          provenance.source_url ? (
            <a
              href={provenance.source_url}
              target="_blank"
              rel="noreferrer noopener"
              className="underline hover:text-slate-700 dark:hover:text-slate-200"
            >
              {provenance.source}
            </a>
          ) : (
            provenance.source
          )
        ) : (
          'Not available'
        )}
        {' · '}Retrieved: {formatDateTime(provenance?.retrieved_at)}
        {lastTradingDay !== undefined && <> · Last trading day: {formatDate(lastTradingDay)}</>}
        {extra}
      </p>
      <span className="flex items-center gap-2">
        {isStale && <StaleBadge />}
        {onRefresh && (
          <Button
            variant="ghost"
            className="px-2 py-1 text-xs"
            onClick={onRefresh}
            loading={refreshing}
          >
            Refresh data
          </Button>
        )}
      </span>
    </div>
  )
}

export function NotAvailable({ reason }: { reason?: string | null }) {
  return (
    <span className="text-slate-600 italic dark:text-slate-400" title={reason ?? undefined}>
      Not available
    </span>
  )
}
