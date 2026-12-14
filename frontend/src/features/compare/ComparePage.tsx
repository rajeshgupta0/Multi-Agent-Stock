import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { runRisk, runTechnical } from '@/api/agents'
import { ApiError } from '@/api/client'
import { PERIODS, type Period } from '@/api/market'
import { searchSecurities } from '@/api/userData'
import { compareKey, getCompare, type CompareMetric, type CompareResponse } from '@/api/workspace'
import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { ErrorState } from '@/components/ui/ErrorState'
import { Skeleton } from '@/components/ui/Skeleton'
import { VirtualTable } from '@/components/ui/Table'
import { formatDate, formatDateTime } from '@/lib/format'
import { METRIC_LABEL, formatMetricValue } from '@/lib/metrics'
import { formatPercent } from '@/lib/money'
import { serverErrorMessage } from '@/lib/errors'
import { DISCLAIMER } from '@/lib/constants'
import { toast } from '@/store/toast'
import type { SecurityMatch } from '@/types/api'

const CompareChart = lazy(() => import('./CompareChart'))
const MAX = 4

interface Picked {
  key: string
  currency: string
}

function parse(param: string | null): string[] {
  return (param ?? '')
    .split(',')
    .map((s) => s.trim().toUpperCase())
    .filter((s) => /^(NSE|BSE|NYSE|NASDAQ):[A-Z0-9.&-]{1,20}$/.test(s))
    .slice(0, MAX)
}

function Picker({
  picked,
  onAdd,
  blockedReason,
}: {
  picked: Picked[]
  onAdd: (s: SecurityMatch) => void
  blockedReason: (s: SecurityMatch) => string | null
}) {
  const [q, setQ] = useState('')
  const results = useQuery({
    queryKey: ['compare-search', q],
    queryFn: () => searchSecurities(q),
    enabled: q.trim().length >= 1,
  })
  const items = results.data?.results.slice(0, 8) ?? []
  return (
    <div className="space-y-2">
      <label htmlFor="compare-search" className="block text-sm font-medium">
        Add a security ({picked.length}/{MAX})
      </label>
      <input
        id="compare-search"
        type="search"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        disabled={picked.length >= MAX}
        placeholder="Company name or symbol"
        className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900"
      />
      {items.length > 0 && (
        <ul
          aria-label="Search results"
          className="divide-y divide-slate-200 rounded-md border border-slate-200 dark:divide-slate-800 dark:border-slate-800"
        >
          {items.map((r) => {
            const reason = blockedReason(r)
            return (
              <li
                key={`${r.exchange}:${r.symbol}`}
                className="flex items-center justify-between gap-2 px-3 py-2 text-sm"
              >
                <span>
                  <span className="font-medium">{r.symbol}</span>{' '}
                  <span className="text-slate-600 dark:text-slate-300">
                    {r.name} · {r.exchange} · {r.currency}
                  </span>
                </span>
                <Button
                  variant="secondary"
                  className="px-3 py-1 text-xs"
                  disabled={reason !== null}
                  title={reason ?? undefined}
                  aria-label={
                    reason
                      ? `${r.symbol}: ${reason}`
                      : `Add ${r.symbol} (${r.exchange}) to the comparison`
                  }
                  onClick={() => {
                    onAdd(r)
                    setQ('')
                  }}
                >
                  Add
                </Button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

type OnDemand = Record<string, CompareMetric[]>

function MetricsTable({ data, extra }: { data: CompareResponse; extra: OnDemand }) {
  const names = data.series[0]?.metrics.map((m) => `${m.agent}:${m.name}`) ?? []
  const value = (key: string, id: string) => {
    const s = data.series.find((x) => x.key === key)
    const [agent, name] = id.split(':')
    const fromTask = s?.metrics.find((m) => m.agent === agent && m.name === name)
    if (fromTask && fromTask.value !== null) return { m: fromTask, via: 'research run' }
    const od = extra[key]?.find((m) => m.agent === agent && m.name === name)
    if (od) return { m: od, via: 'on-demand run' }
    return { m: fromTask, via: null }
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <caption className="mb-2 text-left text-sm text-slate-600 dark:text-slate-300">
          Key metrics from each security’s latest completed research run (or an on-demand agent
          run).
        </caption>
        <thead>
          <tr>
            <th
              scope="col"
              className="border-b border-slate-200 px-3 py-2 text-left font-medium dark:border-slate-800"
            >
              Metric
            </th>
            {data.series.map((s) => (
              <th
                key={s.key}
                scope="col"
                className="border-b border-slate-200 px-3 py-2 text-right font-medium dark:border-slate-800"
              >
                {s.key}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th
              scope="row"
              className="border-b border-slate-200 px-3 py-2 text-left font-normal dark:border-slate-800"
            >
              Price change over the common window
            </th>
            {data.series.map((s) => (
              <td
                key={s.key}
                className="border-b border-slate-200 px-3 py-2 text-right tabular-nums dark:border-slate-800"
              >
                {formatPercent(s.period_change_pct)}
              </td>
            ))}
          </tr>
          {names.map((id) => {
            const [, name = ''] = id.split(':')
            return (
              <tr key={id}>
                <th
                  scope="row"
                  className="border-b border-slate-200 px-3 py-2 text-left font-normal dark:border-slate-800"
                >
                  {METRIC_LABEL[name] ?? name}
                </th>
                {data.series.map((s) => {
                  const { m, via } = value(s.key, id)
                  return (
                    <td
                      key={s.key}
                      className="border-b border-slate-200 px-3 py-2 text-right tabular-nums dark:border-slate-800"
                    >
                      {formatMetricValue(m?.value ?? null, m?.unit ?? null, name)}
                      {m?.value === null || !m ? (
                        <span className="block text-xs text-slate-600 dark:text-slate-300">
                          {m?.reason ?? 'not computed'}
                        </span>
                      ) : via === 'on-demand run' ? (
                        <span className="block text-xs text-slate-600 dark:text-slate-300">
                          on-demand
                        </span>
                      ) : null}
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function ComparePage() {
  const [params, setParams] = useSearchParams()
  const keys = parse(params.get('s'))
  const period: Period = (PERIODS as readonly string[]).includes(params.get('period') ?? '')
    ? (params.get('period') as Period)
    : '1Y'
  const [currencies, setCurrencies] = useState<Record<string, string>>({})
  const [extra, setExtra] = useState<OnDemand>({})
  const [running, setRunning] = useState<string | null>(null)
  const picked: Picked[] = keys.map((k) => ({ key: k, currency: currencies[k] ?? '' }))
  const currency = picked.find((p) => p.currency)?.currency ?? null

  const update = (next: string[], nextPeriod: Period = period) =>
    setParams(next.length ? { s: next.join(','), period: nextPeriod } : { period: nextPeriod })

  const data = useQuery({
    queryKey: compareKey(keys, period),
    queryFn: () => getCompare(keys, period),
    enabled: keys.length >= 2,
  })

  async function runOnDemand(key: string) {
    const [exchange = '', symbol = ''] = key.split(':')
    setRunning(key)
    try {
      const [tech, risk] = await Promise.all([
        runTechnical(exchange, symbol, period),
        runRisk(exchange, symbol, period),
      ])
      const pick = (
        agent: string,
        ms: { name: string; value: number | null; unit: string; reason?: string | null }[],
      ) =>
        ms.map((m) => ({
          agent,
          name: m.name,
          value: m.value,
          unit: m.unit,
          reason: m.reason ?? null,
        }))
      setExtra((e) => ({
        ...e,
        [key]: [...pick('technical', tech.metrics), ...pick('risk', risk.metrics)],
      }))
    } catch (error) {
      toast.error(serverErrorMessage(error, 'The on-demand agent run failed.'))
    } finally {
      setRunning(null)
    }
  }

  const mismatch = data.error instanceof ApiError && data.error.code === 'CURRENCY_MISMATCH'

  return (
    <div className="space-y-6">
      <PageHeader
        title="Compare"
        description="Compare 2–4 securities quoted in the same currency: prices rebased to 100 and key metrics side by side."
      />
      <Card title="Securities">
        <div className="space-y-4">
          {keys.length > 0 && (
            <ul aria-label="Selected securities" className="flex flex-wrap gap-2">
              {keys.map((k) => (
                <li
                  key={k}
                  className="flex items-center gap-1 rounded-full bg-slate-100 py-1 pl-3 pr-1 text-sm dark:bg-slate-800"
                >
                  {k}
                  {currencies[k] ? (
                    <span className="text-xs text-slate-600 dark:text-slate-300">
                      ({currencies[k]})
                    </span>
                  ) : null}
                  <button
                    type="button"
                    aria-label={`Remove ${k}`}
                    onClick={() => update(keys.filter((x) => x !== k))}
                    className="rounded-full px-2 text-slate-600 hover:bg-slate-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:text-slate-300 dark:hover:bg-slate-700"
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
          <Picker
            picked={picked}
            blockedReason={(s) => {
              const key = `${s.exchange}:${s.symbol}`
              if (keys.includes(key)) return 'already added'
              if (currency && s.currency !== currency)
                return `quoted in ${s.currency}; this comparison is in ${currency}`
              return null
            }}
            onAdd={(s) => {
              const key = `${s.exchange}:${s.symbol}`
              setCurrencies((c) => ({ ...c, [key]: s.currency }))
              update([...keys, key])
            }}
          />
          {currency && (
            <p className="text-xs text-slate-600 dark:text-slate-300">
              Only securities quoted in {currency} can be added. Currencies are never mixed in one
              comparison.
            </p>
          )}
          <div>
            <label htmlFor="compare-period" className="mr-2 text-sm font-medium">
              Period
            </label>
            <select
              id="compare-period"
              value={period}
              onChange={(e) => update(keys, e.target.value as Period)}
              className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:border-slate-700 dark:bg-slate-900"
            >
              {PERIODS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
        </div>
      </Card>

      {keys.length < 2 ? (
        <EmptyState
          title="Pick at least two securities to compare."
          description="Use the search box above. You can compare up to four."
        />
      ) : data.isPending ? (
        <Skeleton className="h-80" label="Loading comparison" />
      ) : data.isError ? (
        mismatch ? (
          <Alert kind="error">
            {serverErrorMessage(data.error, 'These securities use different currencies.')}
          </Alert>
        ) : (
          <ErrorState
            error={data.error}
            fallback="Could not load the comparison."
            onRetry={() => void data.refetch()}
          />
        )
      ) : (
        <>
          <Card title={`Price, rebased to 100 (${data.data.currency})`}>
            {data.data.dates.length === 0 ? (
              <p className="text-sm">{data.data.note ?? 'No common trading dates.'}</p>
            ) : (
              <figure
                aria-label={`Prices of ${keys.join(', ')} rebased to 100 on ${formatDate(data.data.dates[0])}`}
              >
                <Suspense fallback={<Skeleton className="h-80" label="Loading chart" />}>
                  <CompareChart
                    dates={data.data.dates}
                    series={data.data.series.map((s) => ({ key: s.key, values: s.rebased }))}
                    currency={data.data.currency}
                  />
                </Suspense>
                <figcaption className="mt-2 text-xs text-slate-600 dark:text-slate-300">
                  Each line is the {data.data.price_basis} divided by its value on the first common
                  trading day ({formatDate(data.data.dates[0])}) × 100. Only days on which every
                  security traded are used.
                </figcaption>
                <details className="mt-3">
                  <summary className="cursor-pointer text-sm font-medium">
                    Show chart data as a table
                  </summary>
                  <div className="mt-2">
                    <VirtualTable
                      caption="Rebased prices by date"
                      rows={data.data.dates.map((d, i) => ({ d, i }))}
                      rowKey={(r) => r.d}
                      columns={[
                        { key: 'date', header: 'Date', cell: (r) => formatDate(r.d) },
                        ...data.data.series.map((s) => ({
                          key: s.key,
                          header: s.key,
                          numeric: true,
                          cell: (r: { i: number }) => s.rebased[r.i]?.toFixed(2) ?? 'Not available',
                        })),
                      ]}
                    />
                  </div>
                </details>
              </figure>
            )}
          </Card>
          <Card title="Key metrics">
            <MetricsTable data={data.data} extra={extra} />
            <ul className="mt-4 space-y-1 text-xs text-slate-600 dark:text-slate-300">
              {data.data.series.map((s) => (
                <li key={s.key}>
                  <span className="font-medium">{s.key}</span>: prices from {s.source ?? 'n/a'}
                  {s.retrieved_at ? `, retrieved ${formatDateTime(s.retrieved_at)}` : ''}
                  {s.served_from === 'stale_cache' ? ' (served from cache)' : ''}.{' '}
                  {s.task_id ? (
                    <>
                      Metrics from the{' '}
                      <Link
                        className="text-brand-700 underline dark:text-brand-50"
                        to={`/research/${s.task_id}`}
                      >
                        {s.task_period} research run
                      </Link>{' '}
                      of {formatDateTime(s.task_completed_at)}.
                    </>
                  ) : (
                    <>
                      No completed research run.{' '}
                      <Button
                        variant="ghost"
                        className="px-2 py-0.5 text-xs underline"
                        loading={running === s.key}
                        disabled={running !== null}
                        onClick={() => void runOnDemand(s.key)}
                      >
                        Run Technical and Risk agents now
                      </Button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </Card>
          <p role="note" className="text-sm font-medium">
            {DISCLAIMER}
          </p>
        </>
      )}
    </div>
  )
}
