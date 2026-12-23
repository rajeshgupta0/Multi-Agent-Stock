import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useEffect, useId, useRef, useState } from 'react'

import { runTechnical, technicalKey, type TechnicalOutput } from '@/api/agents'
import { ApiError } from '@/api/client'
import type { Period } from '@/api/market'
import { Alert } from '@/components/ui/Alert'
import { Button, Spinner } from '@/components/ui/Button'
import { Card, Skeleton } from '@/features/stock/common'
import { PeriodSelector } from '@/features/stock/OverviewTab'
import { ChartDataTable } from '@/components/ChartDataTable'
import { formatDate, formatDateTime } from '@/lib/format'

import { availablePanels, hasData } from './chartPanels'
import { downloadText, indicatorCsv } from './csv'
import { IndicatorCards } from './IndicatorCards'

const TechnicalPlot = lazy(() => import('./TechnicalPlot'))

export const TECHNICAL_STALE_MS = 60 * 60_000 // cached result is reused for an hour
const STEPS = [
  'Fetching validated price history…',
  'Checking data quality…',
  'Computing indicators…',
  'Evaluating conditions…',
  'Writing the explanation…',
]
const DEFAULT_OVERLAYS = ['sma_20', 'sma_50']
const OVERLAY_OPTIONS = [
  { group: 'SMA', keys: ['sma_5', 'sma_20', 'sma_50', 'sma_200'] },
  { group: 'EMA', keys: ['ema_12', 'ema_26', 'ema_20', 'ema_50'] },
]

function useStepLabel(active: boolean): string {
  const [step, setStep] = useState(0)
  useEffect(() => {
    if (!active) return
    const started = Date.now()
    const t = setInterval(() => {
      setStep(Math.min(STEPS.length - 1, Math.floor((Date.now() - started) / 1500)))
    }, 250)
    return () => {
      clearInterval(t)
      setStep(0)
    }
  }, [active])
  return STEPS[step] ?? STEPS[0] ?? ''
}

function MethodologyDrawer({ output, onClose }: { output: TechnicalOutput; onClose: () => void }) {
  const headingId = useId()
  const closeRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    closeRef.current?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={headingId}
        onClick={(e) => e.stopPropagation()}
        className="h-full w-full max-w-lg overflow-y-auto bg-white p-5 shadow-xl dark:bg-slate-900"
      >
        <div className="mb-4 flex items-center justify-between">
          <h2 id={headingId} className="text-lg font-semibold">
            Methodology
          </h2>
          <Button ref={closeRef} variant="ghost" onClick={onClose} aria-label="Close methodology">
            ✕
          </Button>
        </div>
        <dl className="space-y-4 text-sm">
          {output.methodology.map((m) => (
            <div key={m.indicator}>
              <dt className="font-semibold">
                {m.indicator}{' '}
                <span className="font-normal text-slate-600 dark:text-slate-400">· {m.period}</span>
              </dt>
              <dd className="mt-1 font-mono text-xs">{m.formula}</dd>
              {m.notes && (
                <dd className="mt-1 text-xs text-slate-600 dark:text-slate-400">{m.notes}</dd>
              )}
            </div>
          ))}
        </dl>
        <h3 className="mb-2 mt-6 font-semibold">Each value in this result</h3>
        <ul className="space-y-1 text-xs">
          {output.metrics.map((m) => (
            <li key={m.name}>
              <span className="font-medium">{m.name}</span>: {m.formula}
              {m.period && <> ({m.period})</>}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

export function TechnicalTab({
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
  stored?: TechnicalOutput
}) {
  const [overlays, setOverlays] = useState<string[]>(DEFAULT_OVERLAYS)
  const [showMethod, setShowMethod] = useState(false)
  // Auto-runs on open; a cached result younger than an hour is reused (staleTime).
  const query = useQuery({
    queryKey: technicalKey(exchange, symbol, period),
    queryFn: () => runTechnical(exchange, symbol, period),
    staleTime: TECHNICAL_STALE_MS,
    gcTime: TECHNICAL_STALE_MS,
    retry: false,
    enabled: !stored,
  })
  const step = useStepLabel(query.isFetching)
  const out = stored ?? query.data
  const chart = out?.chart_data ?? null
  const currency = out?.security.currency ?? ''
  const missingPanels = chart
    ? (['rsi', 'macd', 'volatility'] as const).filter((p) => !availablePanels(chart).includes(p))
    : []
  const insufficientOverlays = chart ? overlays.filter((k) => !hasData(chart.series[k])) : []

  const toggle = (key: string) =>
    setOverlays((cur) => (cur.includes(key) ? cur.filter((k) => k !== key) : [...cur, key]))

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {onPeriodChange && <PeriodSelector value={period} onChange={onPeriodChange} />}
        <div className="flex flex-wrap items-center gap-2">
          {out && (
            <>
              <Button
                variant="secondary"
                className="px-2 py-1 text-xs"
                onClick={() => setShowMethod(true)}
              >
                Methodology
              </Button>
              {chart && (
                <Button
                  variant="secondary"
                  className="px-2 py-1 text-xs"
                  onClick={() =>
                    downloadText(`${symbol}-${period}-indicators.csv`, indicatorCsv(chart))
                  }
                >
                  Download indicator CSV
                </Button>
              )}
            </>
          )}
          {!stored && (
            <Button onClick={() => void query.refetch()} loading={query.isFetching}>
              Run technical analysis
            </Button>
          )}
        </div>
      </div>

      {query.isFetching && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300"
        >
          <Spinner /> {step}
        </div>
      )}

      {query.isError && (
        <Alert>
          {query.error instanceof ApiError && query.error.status === 503
            ? 'Price data is unavailable right now, so the analysis could not run.'
            : query.error instanceof ApiError
              ? query.error.message
              : 'The technical analysis could not be run.'}
        </Alert>
      )}

      {!stored && query.isPending && !query.isError && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4" aria-hidden="true">
          {Array.from({ length: 8 }, (_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      )}

      {out && (
        <>
          {out.status === 'failed' && <Alert>{out.error ?? 'The analysis failed.'}</Alert>}
          <IndicatorCards output={out} />

          <Card
            title="Indicator charts"
            actions={
              <fieldset className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
                <legend className="sr-only">Moving-average overlays</legend>
                {OVERLAY_OPTIONS.map((g) =>
                  g.keys
                    .filter((k) => chart?.series[k] !== undefined)
                    .map((k) => (
                      <label key={k} className="flex items-center gap-1">
                        <input
                          type="checkbox"
                          className="h-3.5 w-3.5 accent-brand-700"
                          checked={overlays.includes(k)}
                          onChange={() => toggle(k)}
                        />
                        {k.replace('_', ' ').toUpperCase()}
                      </label>
                    )),
                )}
              </fieldset>
            }
          >
            {chart && hasData(chart.series.close) ? (
              <>
                <Suspense fallback={<Skeleton className="h-[820px] w-full" />}>
                  <TechnicalPlot
                    chart={chart}
                    overlays={overlays}
                    currency={currency}
                    symbol={symbol}
                  />
                </Suspense>
                <ChartDataTable
                  caption={`${symbol} indicator values by date`}
                  rows={chart.dates.map((d, i) => ({ d, i }))}
                  rowKey={(r) => r.d}
                  columns={[
                    { key: 'date', header: 'Date', cell: (r) => formatDate(r.d) },
                    ...Object.keys(chart.series)
                      .filter((k) => hasData(chart.series[k]))
                      .map((k) => ({
                        key: k,
                        header: `${k.toUpperCase().replace(/_/g, ' ')}${chart.units[k] ? ` (${chart.units[k]})` : ''}`,
                        numeric: true,
                        cell: (r: { i: number }) => {
                          const v = chart.series[k]?.[r.i]
                          return v === null || v === undefined ? 'n/a' : v.toFixed(2)
                        },
                      })),
                  ]}
                />
                {(missingPanels.length > 0 || insufficientOverlays.length > 0) && (
                  <div className="mt-3 space-y-1" data-testid="insufficient-charts">
                    {missingPanels.map((p) => (
                      <p key={p} className="text-xs text-slate-600 dark:text-slate-400">
                        {p === 'rsi' ? 'RSI' : p === 'macd' ? 'MACD' : 'Volatility'} chart not
                        shown: insufficient data for this period.
                      </p>
                    ))}
                    {insufficientOverlays.map((k) => (
                      <p key={k} className="text-xs text-slate-600 dark:text-slate-400">
                        {k.replace('_', ' ').toUpperCase()}: insufficient data (
                        {out.metrics.find((m) => m.name === k)?.reason ?? 'not enough closes'}).
                      </p>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <p className="py-8 text-center text-sm text-slate-600 dark:text-slate-400">
                Insufficient data: no valid closing prices for this period.
              </p>
            )}
          </Card>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="Conditions">
              {out.findings.length === 0 ? (
                <p className="text-sm text-slate-600 dark:text-slate-400">
                  No conditions could be evaluated.
                </p>
              ) : (
                <ul className="space-y-3">
                  {out.findings.map((f) => (
                    <li key={f.id} className="text-sm">
                      <p className="font-medium">{f.title}</p>
                      <p className="text-xs text-slate-600 dark:text-slate-400">{f.detail}</p>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            <Card title="Explanation">
              <p className="whitespace-pre-line text-sm" data-testid="technical-explanation">
                {out.summary_text}
              </p>
              <p className="mt-3 text-xs text-slate-600 dark:text-slate-400">
                {out.llm_used
                  ? 'Written by the AI model from the computed values only.'
                  : 'Template text (no AI model used).'}{' '}
                Generated {formatDateTime(out.generated_at)}.
              </p>
              <p
                role="note"
                className="mt-3 rounded-md bg-slate-50 p-2 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200"
              >
                {out.disclaimer}
              </p>
            </Card>
          </div>

          {out.provenance[0] && (
            <p className="text-xs text-slate-600 dark:text-slate-400" data-testid="provenance">
              Source: {out.provenance[0].source} · Retrieved:{' '}
              {formatDateTime(out.provenance[0].retrieved_at)} · Last trading day:{' '}
              {out.provenance[0].as_of_date ?? 'Not available'} ·{' '}
              {String(out.inputs_summary.valid_closes ?? 0)} valid closes used
            </p>
          )}
          {showMethod && <MethodologyDrawer output={out} onClose={() => setShowMethod(false)} />}
        </>
      )}
    </div>
  )
}
