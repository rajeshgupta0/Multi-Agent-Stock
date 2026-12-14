import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import { getWorkspaceSummary, workspaceKey, type WatchlistCard } from '@/api/workspace'
import { Sparkline } from '@/components/Sparkline'
import { Badge } from '@/components/ui/Badge'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { ErrorState } from '@/components/ui/ErrorState'
import { Skeleton } from '@/components/ui/Skeleton'
import { StartResearchButton } from '@/features/research/StartResearchButton'
import { StatusChip } from '@/features/research/StatusChip'
import { formatDate, formatDateTime } from '@/lib/format'
import { formatPercent, formatPrice } from '@/lib/money'
import { stockPath } from '@/lib/paths'
import { useAuthStore } from '@/store/auth'

import { GlobalSearch } from './GlobalSearch'

function changeTone(v: number | null): string {
  if (v === null || v === 0) return 'text-slate-700 dark:text-slate-200'
  return v > 0 ? 'text-emerald-700 dark:text-emerald-400' : 'text-red-700 dark:text-red-400'
}

function WatchCard({ card }: { card: WatchlistCard }) {
  const { security: s } = card
  return (
    <li
      data-testid="watch-card"
      className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <Link
            to={stockPath(s.exchange, s.symbol)}
            className="font-semibold hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            {s.symbol}
          </Link>{' '}
          <span className="text-xs text-slate-600 dark:text-slate-300">{s.exchange}</span>
          <p className="truncate text-sm text-slate-600 dark:text-slate-300">{s.name}</p>
        </div>
        {card.is_stale && (
          <Badge tone="warning" title="Prices were retrieved before the latest market close">
            Stale
          </Badge>
        )}
      </div>
      {card.last_close === null ? (
        <p className="text-sm text-slate-600 dark:text-slate-300">
          Not available: no stored prices yet. Open the stock page to load them.
        </p>
      ) : (
        <div className="flex items-end justify-between gap-2">
          <div>
            <p className="text-lg font-semibold tabular-nums">
              {formatPrice(card.last_close, card.currency)}
            </p>
            <p className={`text-sm tabular-nums ${changeTone(card.change_pct)}`}>
              {card.change_pct === null ? 'Change not available' : formatPercent(card.change_pct)}
              <span className="sr-only"> versus the previous close</span>
            </p>
            <p className="text-xs text-slate-600 dark:text-slate-300">
              Close of {formatDate(card.last_trade_date)}
            </p>
          </div>
          {card.sparkline && (
            <Sparkline
              dates={card.sparkline.dates}
              closes={card.sparkline.closes}
              currency={card.currency}
              label={`${s.symbol} recent closes`}
            />
          )}
        </div>
      )}
      <div className="mt-auto flex items-center justify-between gap-2 pt-1">
        <span className="text-xs text-slate-600 dark:text-slate-300">
          {card.retrieved_at
            ? `${card.source} · retrieved ${formatDateTime(card.retrieved_at)}`
            : ''}
        </span>
        <StartResearchButton
          exchange={s.exchange}
          symbol={s.symbol}
          variant="secondary"
          className="px-3 py-1 text-xs"
          label="Research"
        />
      </div>
    </li>
  )
}

function Freshness({
  f,
}: {
  f: {
    newest_retrieved_at: string | null
    oldest_retrieved_at: string | null
    stale_count: number
    missing_count: number
    total: number
  }
}) {
  if (f.total === 0) return null
  const tone = f.stale_count || f.missing_count ? 'warning' : 'success'
  return (
    <div role="status" className="flex flex-wrap items-center gap-2 text-sm">
      <Badge tone={tone}>
        {f.stale_count || f.missing_count
          ? `${f.stale_count} stale · ${f.missing_count} without prices`
          : 'All prices current'}
      </Badge>
      <span className="text-slate-600 dark:text-slate-300">
        {f.oldest_retrieved_at
          ? `Prices retrieved between ${formatDateTime(f.oldest_retrieved_at)} and ${formatDateTime(f.newest_retrieved_at)}`
          : 'No prices stored yet'}
      </span>
    </div>
  )
}

export function WorkspaceHome() {
  const user = useAuthStore((s) => s.user)
  const firstName = user?.full_name?.split(' ')[0]
  const summary = useQuery({ queryKey: workspaceKey, queryFn: getWorkspaceSummary })

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-8 dark:border-slate-800 dark:bg-slate-900">
        <h1 className="text-2xl font-bold tracking-tight">
          {firstName ? `Welcome, ${firstName}` : 'Welcome to your research workspace'}
        </h1>
        <p className="mt-2 text-slate-600 dark:text-slate-300">
          Search a company to start your research.
        </p>
        <div className="mt-5">
          <GlobalSearch variant="hero" />
        </div>
        <p className="mt-2 text-xs text-slate-600 dark:text-slate-300">
          Use ↑ ↓ to move through results, Enter to open one, and Shift+Enter to start a full
          research run. Searches cover your preferred markets (Settings → Preferences).
        </p>
      </section>

      {summary.isPending ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Skeleton className="h-36" label="Loading your workspace" />
          <Skeleton className="h-36" />
          <Skeleton className="h-36" />
        </div>
      ) : summary.isError ? (
        <ErrorState
          error={summary.error}
          fallback="Could not load your workspace."
          onRetry={() => void summary.refetch()}
        />
      ) : (
        <>
          <Card
            title="Watchlist"
            actions={
              <Link
                to="/compare"
                className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-50"
              >
                Compare securities
              </Link>
            }
          >
            <div className="mb-3">
              <Freshness f={summary.data.freshness} />
            </div>
            {summary.data.watchlist.length === 0 ? (
              <EmptyState
                title="Your watchlist is empty."
                description="Add companies from their stock page with the star button to see them here."
              />
            ) : (
              <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {summary.data.watchlist.map((c) => (
                  <WatchCard key={c.item_id} card={c} />
                ))}
              </ul>
            )}
          </Card>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card
              title="Recent research"
              actions={
                <Link
                  to="/research"
                  className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-50"
                >
                  All research
                </Link>
              }
            >
              {summary.data.recent_research.length === 0 ? (
                <p className="text-sm text-slate-600 dark:text-slate-300">No research runs yet.</p>
              ) : (
                <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                  {summary.data.recent_research.map((t) => (
                    <li
                      key={t.task_id}
                      className="flex items-center justify-between gap-2 py-2 text-sm"
                    >
                      <Link to={`/research/${t.task_id}`} className="font-medium hover:underline">
                        {t.security.symbol} · {t.analysis_period}
                      </Link>
                      <span className="flex items-center gap-2">
                        <span className="text-xs text-slate-600 dark:text-slate-300">
                          {formatDateTime(t.created_at)}
                        </span>
                        <StatusChip status={t.status} />
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            <Card
              title="Recent reports"
              actions={
                <Link
                  to="/reports"
                  className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-50"
                >
                  All reports
                </Link>
              }
            >
              {summary.data.recent_reports.length === 0 ? (
                <p className="text-sm text-slate-600 dark:text-slate-300">
                  No reports generated yet.
                </p>
              ) : (
                <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                  {summary.data.recent_reports.map((r) => (
                    <li
                      key={`${r.task_id}-${r.format}`}
                      className="flex items-center justify-between gap-2 py-2 text-sm"
                    >
                      <Link
                        to={`/reports?task=${r.task_id}`}
                        className="font-medium hover:underline"
                      >
                        {r.security.symbol} report
                      </Link>
                      <span className="text-xs text-slate-600 dark:text-slate-300">
                        {r.format.toUpperCase()} · {formatDateTime(r.created_at)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
