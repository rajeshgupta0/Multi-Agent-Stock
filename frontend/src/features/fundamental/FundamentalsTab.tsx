import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense } from 'react'

import { fundamentalKey, runFundamental, type FundamentalOutput } from '@/api/agents'
import type { Period } from '@/api/market'
import { Badge, type BadgeTone } from '@/components/ui/Badge'
import { Card } from '@/components/ui/Card'
import { ErrorState } from '@/components/ui/ErrorState'
import { Skeleton } from '@/components/ui/Skeleton'
import { Table } from '@/components/ui/Table'
import { Tooltip } from '@/components/ui/Tooltip'
import { PeriodSelector } from '@/features/stock/OverviewTab'
import { formatDate, formatDateTime } from '@/lib/format'
import { formatMetricValue, METRIC_LABEL } from '@/lib/metrics'
import { DISCLAIMER } from '@/lib/constants'

const FinancialCharts = lazy(() => import('./FinancialCharts'))
const STALE_MS = 60 * 60 * 1000

const label = (name: string) =>
  METRIC_LABEL[name] ??
  name
    .replace(/_pct$/, ' %')
    .replace(/_/g, ' ')
    .replace(/^./, (c) => c.toUpperCase())

const DIRECTION_TONE: Record<string, BadgeTone> = {
  improving: 'success',
  declining: 'danger',
  stable: 'neutral',
  'n/a': 'neutral',
}

function History({ out }: { out: FundamentalOutput }) {
  const periods = [...new Set(out.history.flatMap((r) => r.values.map((v) => v.period_end)))].slice(
    0,
    5,
  )
  return (
    <Table
      caption="Reported history (newest first)"
      rows={out.history}
      rowKey={(r) => r.metric}
      columns={[
        { key: 'metric', header: 'Metric', cell: (r) => label(r.metric) },
        ...periods.map((p) => ({
          key: p,
          header: formatDate(p),
          numeric: true,
          cell: (r: FundamentalOutput['history'][number]) =>
            formatMetricValue(
              r.values.find((v) => v.period_end === p)?.value ?? null,
              r.unit,
              r.metric,
            ),
        })),
        {
          key: 'dir',
          header: 'Change vs previous',
          cell: (r) => (
            <span className="flex items-center gap-2">
              <span className="tabular-nums">{formatMetricValue(r.change_pct, '%')}</span>
              <Badge tone={DIRECTION_TONE[r.direction] ?? 'neutral'}>{r.direction}</Badge>
            </span>
          ),
        },
      ]}
    />
  )
}

function Peers({ out }: { out: FundamentalOutput }) {
  const pc = out.peer_comparison
  if (!pc || Object.keys(pc.company).length === 0) {
    return <p className="text-sm">{pc?.note ?? 'No peer comparison is available.'}</p>
  }
  const keys = Object.keys(pc.company)
  return (
    <>
      <Table
        caption={`Compared with ${pc.peers.length} peer(s): ${pc.peers.map((p) => p.symbol).join(', ') || 'none'}${pc.basis ? `. Chosen by: ${pc.basis}` : ''}`}
        rows={keys}
        rowKey={(k) => k}
        columns={[
          { key: 'm', header: 'Metric', cell: (k) => label(k) },
          {
            key: 'c',
            header: 'Company',
            numeric: true,
            cell: (k) => formatMetricValue(pc.company[k] ?? null, null, k),
          },
          {
            key: 'p',
            header: 'Peer median',
            numeric: true,
            cell: (k) => formatMetricValue(pc.peer_median[k] ?? null, null, k),
          },
          {
            key: 'n',
            header: 'Peers with data',
            numeric: true,
            cell: (k) => String(pc.peers_with_data[k] ?? 0),
          },
          {
            key: 'pos',
            header: 'Position',
            cell: (k) => pc.position[k]?.replace('_', ' ') ?? 'unavailable',
          },
        ]}
      />
      {pc.note && <p className="mt-2 text-xs text-slate-600 dark:text-slate-300">{pc.note}</p>}
    </>
  )
}

const KEY_FIGURES: { name: string; title: string; reported?: boolean }[] = [
  { name: 'total_revenue', title: 'Revenue', reported: true },
  { name: 'net_income', title: 'Earnings (net income)', reported: true },
  { name: 'net_margin', title: 'Net margin' },
  { name: 'debt_to_equity', title: 'Debt to equity' },
  { name: 'pe_ratio', title: 'P/E' },
  { name: 'pb_ratio', title: 'P/B' },
  { name: 'roe', title: 'ROE' },
]

/** Stored values only: the latest reported year, or the calculated metric. */
function KeyFigures({ out }: { out: FundamentalOutput }) {
  return (
    <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" data-testid="key-figures">
      {KEY_FIGURES.map(({ name, title, reported }) => {
        const row = reported ? out.history.find((r) => r.metric === name) : undefined
        const metric = reported ? undefined : out.metrics.find((m) => m.name === name)
        const value = (reported ? row?.values[0]?.value : metric?.value) ?? null
        const note =
          value === null
            ? (metric?.reason ?? 'not reported by the provider')
            : row?.values[0]
              ? `Year ending ${formatDate(row.values[0].period_end)}`
              : metric?.period
        return (
          <li key={name} className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
            <p className="text-sm font-medium">{title}</p>
            <p className="mt-1 text-xl font-bold tabular-nums">
              {formatMetricValue(value, row?.unit ?? metric?.unit ?? null, name)}
            </p>
            {note && <p className="text-xs text-slate-600 dark:text-slate-300">{note}</p>}
          </li>
        )
      })}
    </ul>
  )
}

export function FundamentalsTab({
  exchange,
  symbol,
  period,
  onPeriodChange,
  stored,
}: {
  exchange: string
  symbol: string
  period: Period
  onPeriodChange?: (p: Period) => void
  /** Show this stored output of a research run instead of running the agent. */
  stored?: FundamentalOutput
}) {
  const query = useQuery({
    queryKey: fundamentalKey(exchange, symbol, period),
    queryFn: () => runFundamental(exchange, symbol, period),
    staleTime: STALE_MS,
    gcTime: STALE_MS,
    retry: false,
    enabled: !stored,
  })
  const out = stored ?? query.data

  return (
    <div className="space-y-6">
      {onPeriodChange && <PeriodSelector value={period} onChange={onPeriodChange} />}
      {!stored && query.isPending ? (
        <div className="grid gap-3 sm:grid-cols-3">
          <Skeleton className="h-24" label="Running the Fundamental agent" />
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
        </div>
      ) : query.isError ? (
        <ErrorState
          error={query.error}
          fallback="The Fundamental agent could not run."
          onRetry={() => void query.refetch()}
        />
      ) : out ? (
        <>
          <Card title="Summary">
            <p className="text-sm leading-relaxed">{out.summary_text}</p>
            {out.currency_check?.note && (
              <p className="mt-2 text-sm text-amber-900 dark:text-amber-200">
                {out.currency_check.note}
              </p>
            )}
          </Card>
          <Card title="Key figures">
            <KeyFigures out={out} />
          </Card>
          <Card title="All ratios">
            <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {out.metrics.map((m) => (
                <li
                  key={m.name}
                  data-testid={`fundamental-metric-${m.name}`}
                  className="rounded-lg border border-slate-200 p-3 dark:border-slate-800"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium">{label(m.name)}</span>
                    <Tooltip
                      label={`How ${label(m.name)} is calculated`}
                      content={`${m.formula}${m.period ? ` (${m.period})` : ''}`}
                    />
                  </div>
                  <p className="mt-1 text-xl font-bold tabular-nums">
                    {formatMetricValue(m.value, m.unit, m.name)}
                  </p>
                  {m.value === null && m.reason && (
                    <p className="text-xs text-slate-600 dark:text-slate-300">{m.reason}</p>
                  )}
                </li>
              ))}
            </ul>
          </Card>
          {out.history.length > 0 && (
            <Card title="Historical comparison">
              <Suspense fallback={<Skeleton className="h-72" />}>
                <FinancialCharts history={out.history} />
              </Suspense>
              <History out={out} />
            </Card>
          )}
          <Card title="Peer comparison">
            <Peers out={out} />
          </Card>
          {out.findings.length > 0 && (
            <Card title="Findings">
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {out.findings.map((f) => (
                  <li key={f.id}>
                    {f.title}
                    {f.detail && f.detail !== f.title ? ` — ${f.detail}` : ''}
                  </li>
                ))}
              </ul>
            </Card>
          )}
          {out.data_gaps.length > 0 && (
            <Card title="Data gaps">
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {out.data_gaps.map((g) => (
                  <li key={g.field}>
                    {label(g.field)}: {g.reason}
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <p className="text-xs text-slate-600 dark:text-slate-300">
            Sources:{' '}
            {out.provenance
              .map((p) => `${p.source} (retrieved ${formatDateTime(p.retrieved_at)})`)
              .join('; ') || 'none'}
            . Generated {formatDateTime(out.generated_at)}.
          </p>
          <p role="note" className="text-sm font-medium">
            {DISCLAIMER}
          </p>
        </>
      ) : null}
    </div>
  )
}
