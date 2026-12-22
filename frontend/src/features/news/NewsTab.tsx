import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useMemo, useState } from 'react'
import { ChartDataTable } from '@/components/ChartDataTable'

import {
  EVENT_TYPES,
  NEWS_WINDOWS,
  newsAgentKey,
  runNews,
  type CorporateEvent,
  type EventType,
  type NewsArticleOut,
  type NewsConflict,
  type NewsSentimentOutput,
  type NewsWindow,
  type SentimentLabel,
} from '@/api/agents'
import { ApiError } from '@/api/client'
import { Alert } from '@/components/ui/Alert'
import { Button, Spinner } from '@/components/ui/Button'
import { Card, Skeleton } from '@/features/stock/common'
import { SegmentedControl } from '@/features/stock/OverviewTab'
import { formatDate, formatDateTime } from '@/lib/format'

import {
  applyFilters,
  DEFAULT_FILTERS,
  EVENT_LABEL,
  isFiltered,
  SOURCE_TYPE_LABEL,
  type NewsFilters,
} from './filters'

const NewsCharts = lazy(() => import('./NewsCharts'))

export const NEWS_STALE_MS = 30 * 60_000

const FIELD_LABEL: Record<NewsConflict['field'], string> = {
  deal_value: 'Deal value',
  date: 'Date',
  counterparty: 'Counterparty',
  outcome: 'Outcome',
}

const CHIP: Record<SentimentLabel, string> = {
  positive: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200',
  negative: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200',
  neutral: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200',
}

function Badge({
  children,
  tone,
}: {
  children: string
  tone: 'green' | 'amber' | 'red' | 'slate' | 'blue'
}) {
  const tones = {
    green: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200',
    amber: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200',
    red: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200',
    slate: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200',
    blue: 'bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-200',
  }
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${tones[tone]}`}>
      {children}
    </span>
  )
}

function SentimentChip({ a }: { a: NewsArticleOut }) {
  if (!a.sentiment) return <Badge tone="slate">Sentiment: Not available</Badge>
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${CHIP[a.sentiment]}`}>
      {a.sentiment[0]?.toUpperCase() + a.sentiment.slice(1)}
      {a.confidence && ` · ${a.confidence} confidence`}
    </span>
  )
}

function ExternalLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="underline hover:text-brand-700"
    >
      {children}
    </a>
  )
}

function EmptyState({ out }: { out: NewsSentimentOutput }) {
  const notConfigured = (out.news_reason ?? '').includes('no news source is configured')
  return (
    <div
      data-testid="news-empty"
      className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-600 dark:border-slate-700 dark:text-slate-400"
    >
      <p className="font-medium">
        {notConfigured
          ? 'News source not configured'
          : `No relevant news in the last ${out.window_days ?? 30} days`}
      </p>
      {out.news_reason && !notConfigured && <p className="mt-1 text-xs">{out.news_reason}</p>}
      {out.data_gaps.length > 0 && (
        <ul className="mt-3 space-y-1 text-xs">
          {out.data_gaps
            .filter((g) => g.field === 'news_source')
            .map((g) => (
              <li key={g.reason}>{g.reason}</li>
            ))}
        </ul>
      )}
    </div>
  )
}

function FiltersBar({
  value,
  onChange,
}: {
  value: NewsFilters
  onChange: (f: NewsFilters) => void
}) {
  const set = <K extends keyof NewsFilters>(k: K, v: NewsFilters[K]) =>
    onChange({ ...value, [k]: v })
  const select =
    'rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900'
  return (
    <form
      role="search"
      aria-label="Filter articles"
      className="flex flex-wrap items-end gap-3 text-sm"
      onSubmit={(e) => e.preventDefault()}
    >
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600 dark:text-slate-400">Search headlines</span>
        <input
          type="search"
          className={select}
          value={value.search}
          onChange={(e) => set('search', e.target.value)}
          placeholder="e.g. contract"
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600 dark:text-slate-400">Sentiment</span>
        <select
          className={select}
          value={value.sentiment}
          onChange={(e) => set('sentiment', e.target.value as NewsFilters['sentiment'])}
        >
          <option value="all">All</option>
          <option value="positive">Positive</option>
          <option value="negative">Negative</option>
          <option value="neutral">Neutral</option>
        </select>
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600 dark:text-slate-400">Event type</span>
        <select
          className={select}
          value={value.eventType}
          onChange={(e) => set('eventType', e.target.value as NewsFilters['eventType'])}
        >
          <option value="all">All</option>
          {EVENT_TYPES.map((t) => (
            <option key={t} value={t}>
              {EVENT_LABEL[t]}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600 dark:text-slate-400">Source type</span>
        <select
          className={select}
          value={value.sourceType}
          onChange={(e) => set('sourceType', e.target.value as NewsFilters['sourceType'])}
        >
          <option value="all">All</option>
          <option value="news">News</option>
          <option value="official_announcement">Official announcement</option>
          <option value="regulatory_filing">Regulatory filing</option>
        </select>
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600 dark:text-slate-400">From</span>
        <input
          type="date"
          className={select}
          value={value.from}
          onChange={(e) => set('from', e.target.value)}
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-slate-600 dark:text-slate-400">To</span>
        <input
          type="date"
          className={select}
          value={value.to}
          onChange={(e) => set('to', e.target.value)}
        />
      </label>
      {isFiltered(value) && (
        <Button
          variant="ghost"
          className="px-2 py-1 text-xs"
          onClick={() => onChange(DEFAULT_FILTERS)}
        >
          Clear filters
        </Button>
      )}
    </form>
  )
}

function EventCard({ e }: { e: CorporateEvent }) {
  const [open, setOpen] = useState(false)
  return (
    <li
      className="rounded-lg border border-slate-200 p-3 dark:border-slate-800"
      data-testid="event-card"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={e.official_confirmed ? 'green' : 'blue'}>
          {e.official_confirmed ? 'Official' : 'Media only'}
        </Badge>
        {e.has_conflicts && <Badge tone="red">Conflicting reports</Badge>}
        {e.verification === 'unverified' && !e.has_conflicts && (
          <Badge tone="amber">Unverified</Badge>
        )}
        <span className="text-xs text-slate-600 dark:text-slate-400">
          {e.confirmation} · first reported {formatDateTime(e.earliest_published_at)}
        </span>
      </div>
      <p className="mt-1 text-sm font-medium">{e.title}</p>
      {e.unverified_reasons.length > 0 && (
        <p className="text-xs text-amber-700 dark:text-amber-300">
          {e.unverified_reasons.join('; ')}
        </p>
      )}
      <button
        type="button"
        className="mt-1 text-xs text-brand-700 underline"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open
          ? 'Hide sources'
          : `Show ${e.sources.length} source${e.sources.length === 1 ? '' : 's'}`}
      </button>
      {open && (
        <ul className="mt-2 space-y-1 text-xs">
          {e.sources.map((s) => (
            <li key={s.article_id}>
              <ExternalLink href={s.url}>{s.source_name ?? s.url}</ExternalLink> ·{' '}
              {SOURCE_TYPE_LABEL[s.source_type]} · {formatDateTime(s.published_at)}
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

function EventsSection({
  events,
  filter,
}: {
  events: CorporateEvent[]
  filter: EventType | 'all'
}) {
  const shown = events.filter((e) => filter === 'all' || e.event_type === filter)
  const groups = EVENT_TYPES.map(
    (t) => [t, shown.filter((e) => e.event_type === t)] as const,
  ).filter(([, g]) => g.length)
  return (
    <Card title="Corporate events">
      {groups.length === 0 ? (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          No corporate events match the filters.
        </p>
      ) : (
        <div className="space-y-4">
          {groups.map(([type, list]) => (
            <section key={type} aria-label={EVENT_LABEL[type]}>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
                {EVENT_LABEL[type]} ({list.length})
              </h3>
              <ul className="space-y-2">
                {list.map((e) => (
                  <EventCard key={e.cluster_id} e={e} />
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </Card>
  )
}

function ArticleItem({ a }: { a: NewsArticleOut }) {
  return (
    <li
      className="border-b border-slate-100 py-3 last:border-0 dark:border-slate-800"
      data-testid="article"
    >
      <a
        href={a.url}
        target="_blank"
        rel="noopener noreferrer"
        className="font-medium hover:text-brand-700 hover:underline"
      >
        {a.headline}
      </a>
      <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-400">
        {a.source_name ?? a.provider} · {SOURCE_TYPE_LABEL[a.source_type]} · Published{' '}
        {formatDateTime(a.published_at)} · Retrieved {formatDateTime(a.retrieved_at)}
      </p>
      <div className="mt-1 flex flex-wrap items-center gap-2">
        <SentimentChip a={a} />
        {a.flags.includes('model_disagreement') && (
          <span title="FinBERT and the AI model gave different labels">
            <Badge tone="amber">Model disagreement</Badge>
          </span>
        )}
        {a.events
          .filter((t) => t !== 'other')
          .map((t) => (
            <Badge key={t} tone="slate">
              {EVENT_LABEL[t]}
            </Badge>
          ))}
      </div>
      {a.rationale && (
        <p className="mt-1 text-xs italic text-slate-600 dark:text-slate-400">{a.rationale}</p>
      )}
      {a.summary && a.summary !== a.headline && <p className="mt-1 text-sm">{a.summary}</p>}
    </li>
  )
}

export function ConflictsPanel({ conflicts }: { conflicts: NewsConflict[] }) {
  if (conflicts.length === 0) return null
  return (
    <Card title="Conflicting reports">
      <div className="space-y-4">
        {conflicts.map((c) => (
          <table
            key={`${c.cluster_id}-${c.field}`}
            className="w-full text-left text-sm"
            data-testid="conflict-table"
          >
            <caption className="mb-1 text-left text-xs text-slate-600 dark:text-slate-400">
              {FIELD_LABEL[c.field]} — “{c.event_title}”
            </caption>
            <thead>
              <tr className="text-xs text-slate-600 dark:text-slate-400">
                <th scope="col" className="py-1">
                  Field
                </th>
                <th scope="col" className="py-1">
                  Source
                </th>
                <th scope="col" className="py-1">
                  Reported value
                </th>
              </tr>
            </thead>
            <tbody>
              {c.values_by_source.map((v) => (
                <tr
                  key={`${v.url}-${v.value}`}
                  className="border-t border-slate-100 dark:border-slate-800"
                >
                  <td className="py-1">{FIELD_LABEL[c.field]}</td>
                  <td className="py-1">
                    <ExternalLink href={v.url}>{v.source}</ExternalLink>
                  </td>
                  <td className="py-1 font-medium">{v.value}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
      </div>
    </Card>
  )
}

export function NewsTab({
  exchange,
  symbol,
  stored,
}: {
  exchange: string
  symbol: string
  /** Show this stored output of a research run instead of running the agent. */
  stored?: NewsSentimentOutput
}) {
  const [days, setDays] = useState<NewsWindow>(30)
  const [filters, setFilters] = useState<NewsFilters>(DEFAULT_FILTERS)
  const query = useQuery({
    queryKey: newsAgentKey(exchange, symbol, days),
    queryFn: () => runNews(exchange, symbol, days),
    staleTime: NEWS_STALE_MS,
    gcTime: NEWS_STALE_MS,
    retry: false,
    enabled: !stored,
  })
  const out = stored ?? query.data
  const articles = useMemo(() => (out ? applyFilters(out.articles, filters) : []), [out, filters])

  return (
    <div className="space-y-6">
      {!stored && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SegmentedControl
            label="News window"
            options={NEWS_WINDOWS.map((d) => ({ value: String(d), label: `${d} days` }))}
            value={String(days)}
            onChange={(v) => setDays(Number(v) as NewsWindow)}
          />
          <Button onClick={() => void query.refetch()} loading={query.isFetching}>
            Run news analysis
          </Button>
        </div>
      )}

      {query.isFetching && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300"
        >
          <Spinner /> Retrieving news and scoring sentiment…
        </div>
      )}
      {query.isError && (
        <Alert>
          {query.error instanceof ApiError
            ? query.error.message
            : 'The news analysis could not be run.'}
        </Alert>
      )}
      {!stored && query.isPending && !query.isError && <Skeleton className="h-64 w-full" />}

      {out && (
        <>
          {out.status === 'failed' && <Alert>{out.error ?? 'The analysis failed.'}</Alert>}
          {!out.news_available ? (
            <EmptyState out={out} />
          ) : (
            <>
              <Card title="Sentiment overview">
                {out.aggregate && (
                  <>
                    <Suspense fallback={<Skeleton className="h-60 w-full" />}>
                      <NewsCharts aggregate={out.aggregate} timeline={out.timeline} />
                    </Suspense>
                    <ChartDataTable
                      caption="Articles per day by sentiment"
                      rows={out.timeline}
                      rowKey={(t) => t.date}
                      columns={[
                        { key: 'd', header: 'Date', cell: (t) => formatDate(t.date) },
                        {
                          key: 'p',
                          header: 'Positive',
                          numeric: true,
                          cell: (t) => String(t.positive),
                        },
                        {
                          key: 'n',
                          header: 'Negative',
                          numeric: true,
                          cell: (t) => String(t.negative),
                        },
                        {
                          key: 'u',
                          header: 'Neutral',
                          numeric: true,
                          cell: (t) => String(t.neutral),
                        },
                        {
                          key: 's',
                          header: 'Mean score',
                          numeric: true,
                          cell: (t) => (t.mean_score === null ? 'n/a' : t.mean_score.toFixed(2)),
                        },
                      ]}
                    />
                    <p
                      className="mt-3 text-xs text-slate-600 dark:text-slate-400"
                      data-testid="score-explanation"
                    >
                      {out.aggregate.score_explanation}
                    </p>
                    <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                      {out.aggregate.scored_count} of {out.aggregate.article_count} articles scored
                      · FinBERT: {out.methods.finbert ?? 'Not available'} · AI model:{' '}
                      {out.methods.llm ?? 'Not available'}
                    </p>
                  </>
                )}
              </Card>

              <FiltersBar value={filters} onChange={setFilters} />
              <EventsSection events={out.corporate_events} filter={filters.eventType} />
              <ConflictsPanel conflicts={out.conflicts} />

              <Card
                title={`Articles (${articles.length}${isFiltered(filters) ? ` of ${out.articles.length}` : ''})`}
              >
                {articles.length === 0 ? (
                  <p className="text-sm text-slate-600 dark:text-slate-400">
                    No articles match the filters.
                  </p>
                ) : (
                  <ul>
                    {articles.map((a) => (
                      <ArticleItem key={a.id} a={a} />
                    ))}
                  </ul>
                )}
              </Card>
            </>
          )}

          <Card title="Summary">
            <p className="text-sm" data-testid="news-summary">
              {out.summary_text}
            </p>
            {out.data_gaps.length > 0 && (
              <details className="mt-3 text-xs text-slate-600 dark:text-slate-400">
                <summary>Data gaps ({out.data_gaps.length})</summary>
                <ul className="mt-1 list-disc pl-5">
                  {out.data_gaps.map((g, i) => (
                    <li key={`${g.field}-${i}`}>
                      {g.reason} — {g.impact}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <p className="mt-3 text-xs text-slate-600 dark:text-slate-400">
              Generated {formatDateTime(out.generated_at)}.
            </p>
            <p
              role="note"
              className="mt-3 rounded-md bg-slate-50 p-2 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200"
            >
              {out.disclaimer}
            </p>
          </Card>
        </>
      )}
    </div>
  )
}
