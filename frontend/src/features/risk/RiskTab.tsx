import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useId } from 'react'

import {
  riskKey,
  runRisk,
  type ConflictEvidence,
  type MetricValue,
  type RiskFlag,
  type RiskOutput,
  type Severity,
} from '@/api/agents'
import { ApiError } from '@/api/client'
import type { Period } from '@/api/market'
import { Alert } from '@/components/ui/Alert'
import { ChartDataTable } from '@/components/ChartDataTable'
import { Button, Spinner } from '@/components/ui/Button'
import { Card, Skeleton } from '@/features/stock/common'
import { PeriodSelector } from '@/features/stock/OverviewTab'
import { formatDate, formatDateTime } from '@/lib/format'

import {
  ConflictingFindingsPanel,
  DrawdownCard,
  FinancialRisksPanel,
  OverallRiskPanel,
  ScenarioCards,
  SectorRisksPanel,
  UncertaintyPanel,
  VolatilityPanel,
} from './RiskSections'

const RiskCharts = lazy(() => import('./RiskCharts'))

export const RISK_STALE_MS = 60 * 60_000

const AGENT_LABEL: Record<ConflictEvidence['agent'], string> = {
  fundamental: 'Fundamental',
  technical: 'Technical',
  news_sentiment: 'News & Sentiment',
  risk: 'Risk',
}

const SEVERITY_ORDER: Severity[] = ['high', 'medium', 'low']
const SEVERITY_STYLE: Record<Severity, string> = {
  high: 'border-red-300 bg-red-50 dark:border-red-900 dark:bg-red-950/40',
  medium: 'border-amber-300 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/40',
  low: 'border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900/50',
}

/** Metric cards shown, in order, with plain-language titles. */
const CARDS: { name: string; title: string }[] = [
  { name: 'volatility_annualised', title: 'Annualised volatility' },
  { name: 'max_drawdown_pct', title: 'Maximum drawdown' },
  { name: 'drawdown_duration_days', title: 'Peak-to-trough duration' },
  { name: 'var_95_1d_pct', title: '1-day VaR (95%)' },
  { name: 'cvar_95_1d_pct', title: '1-day CVaR (95%)' },
  { name: 'beta', title: 'Beta vs benchmark' },
  { name: 'correlation', title: 'Correlation vs benchmark' },
  { name: 'downside_deviation_pct', title: 'Downside deviation' },
  { name: 'worst_day_pct', title: 'Worst day' },
  { name: 'worst_week_pct', title: 'Worst week' },
  { name: 'worst_month_pct', title: 'Worst month' },
  { name: 'pct_down_days', title: 'Down days' },
]

function formatMetric(m: MetricValue): string {
  if (m.value === null) return ''
  if (m.name.startsWith('var_') || m.name.startsWith('cvar_')) return `−${m.value.toFixed(2)}%`
  if (m.unit.startsWith('%')) return `${m.value.toFixed(2)}%`
  if (m.unit === 'trading days') return `${m.value} trading days`
  return m.value.toFixed(2)
}

export function MetricCard({ metric, title }: { metric: MetricValue | undefined; title: string }) {
  const tipId = useId()
  const missing = !metric || metric.value === null
  return (
    <div
      data-testid={`risk-metric-${metric?.name ?? title}`}
      className={`rounded-lg border p-3 ${
        missing
          ? 'border-dashed border-slate-300 bg-slate-50 dark:border-slate-700 dark:bg-slate-900/50'
          : 'border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-600 dark:text-slate-400">
          {title}
        </p>
        {metric && (
          <span className="group relative">
            <button
              type="button"
              aria-label={`How ${title} is calculated`}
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
              {metric.formula}
              {metric.period && <> · Period: {metric.period}</>}
            </span>
          </span>
        )}
      </div>
      {missing ? (
        <div className="mt-1">
          <p className="text-sm font-semibold text-slate-600 dark:text-slate-300">Not available</p>
          <p className="text-xs text-slate-600 dark:text-slate-400">
            {metric?.reason ?? 'Not computed.'}
          </p>
        </div>
      ) : (
        <div className="mt-1">
          <p className="text-xl font-bold tabular-nums">{formatMetric(metric)}</p>
          <p className="text-xs text-slate-600 dark:text-slate-400">{metric.unit}</p>
        </div>
      )}
    </div>
  )
}

function FlagsSection({ flags }: { flags: RiskFlag[] }) {
  if (flags.length === 0)
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        No risk flags were raised by the rules.
      </p>
    )
  return (
    <div className="space-y-4">
      {SEVERITY_ORDER.map((sev) => {
        const list = flags.filter((f) => f.severity === sev)
        if (list.length === 0) return null
        return (
          <section key={sev} aria-label={`${sev} severity`}>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
              {sev} severity ({list.length})
            </h3>
            <ul className="space-y-2">
              {list.map((f) => (
                <li
                  key={f.id}
                  data-testid={`flag-${f.id}`}
                  className={`rounded-lg border p-3 ${SEVERITY_STYLE[sev]}`}
                >
                  <p className="text-sm font-medium">
                    {f.title}
                    {f.general && (
                      <span className="ml-2 rounded-full bg-slate-200 px-2 py-0.5 text-xs font-normal text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                        General consideration
                      </span>
                    )}
                  </p>
                  <p className="mt-0.5 text-xs text-slate-700 dark:text-slate-300">{f.detail}</p>
                  <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-400">
                    Category: {f.category}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        )
      })}
    </div>
  )
}

function ConflictsTable({ output }: { output: RiskOutput }) {
  if (output.cross_agent_conflicts.length === 0)
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        No cross-agent conflicts were detected.
      </p>
    )
  return (
    <table className="w-full text-left text-sm" data-testid="risk-conflicts">
      <thead>
        <tr className="text-xs text-slate-600 dark:text-slate-400">
          <th scope="col" className="w-1/2 py-1 pr-3">
            Finding A (agent)
          </th>
          <th scope="col" className="w-1/2 py-1">
            Finding B (agent)
          </th>
        </tr>
      </thead>
      <tbody>
        {output.cross_agent_conflicts.map((c) => (
          <tr key={c.rule_id} className="border-t border-slate-100 align-top dark:border-slate-800">
            <td className="py-2 pr-3">
              <p>{c.finding_a.statement}</p>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                ({AGENT_LABEL[c.finding_a.agent]})
              </p>
            </td>
            <td className="py-2">
              <p>{c.finding_b.statement}</p>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                ({AGENT_LABEL[c.finding_b.agent]})
              </p>
              <p className="mt-1 text-xs italic text-slate-600 dark:text-slate-400">{c.note}</p>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const CONFIDENCE_STYLE = {
  high: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200',
  medium: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200',
  low: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200',
} as const

export function RiskTab({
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
  stored?: RiskOutput
}) {
  const query = useQuery({
    queryKey: riskKey(exchange, symbol, period),
    queryFn: () => runRisk(exchange, symbol, period),
    staleTime: RISK_STALE_MS,
    gcTime: RISK_STALE_MS,
    retry: false,
    enabled: !stored,
  })
  const out = stored ?? query.data
  const byName = new Map((out?.metrics ?? []).map((m) => [m.name, m]))
  const dd = out?.drawdown

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {onPeriodChange && <PeriodSelector value={period} onChange={onPeriodChange} />}
        {!stored && (
          <Button onClick={() => void query.refetch()} loading={query.isFetching}>
            Run risk analysis
          </Button>
        )}
      </div>

      {query.isFetching && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300"
        >
          <Spinner /> Running the other agents and computing risk metrics…
        </div>
      )}
      {query.isError && (
        <Alert>
          {query.error instanceof ApiError
            ? query.error.message
            : 'The risk analysis could not be run.'}
        </Alert>
      )}
      {!stored && query.isPending && !query.isError && <Skeleton className="h-64 w-full" />}

      {out && (
        <>
          {out.status === 'failed' && <Alert>{out.error ?? 'The risk analysis failed.'}</Alert>}

          {out.data_confidence && (
            <div className="flex flex-wrap items-center gap-3" data-testid="confidence">
              <span
                className={`rounded-full px-3 py-1 text-sm font-medium ${CONFIDENCE_STYLE[out.data_confidence.level]}`}
              >
                Data confidence: {out.data_confidence.level} ({out.data_confidence.score}/100)
              </span>
              <details className="text-xs text-slate-600 dark:text-slate-400">
                <summary>How this is scored</summary>
                <ul className="mt-1 list-disc pl-5">
                  {out.data_confidence.components.map((c) => (
                    <li key={c.name}>
                      {c.name}: {c.points}/{c.max_points} — {c.detail}
                    </li>
                  ))}
                </ul>
              </details>
            </div>
          )}

          {out.overall_risk && (
            <Card title="Overall risk level">
              <OverallRiskPanel overall={out.overall_risk} />
            </Card>
          )}

          {(out.historical_volatility || out.maximum_drawdown) && (
            <div className="grid gap-6 lg:grid-cols-2">
              {out.historical_volatility && (
                <Card title="Historical volatility">
                  <VolatilityPanel hv={out.historical_volatility} />
                </Card>
              )}
              {out.maximum_drawdown && (
                <Card title="Maximum drawdown">
                  <DrawdownCard md={out.maximum_drawdown} currency={out.security.currency} />
                </Card>
              )}
            </div>
          )}

          <Card title="Risk charts">
            <Suspense fallback={<Skeleton className="h-72 w-full" />}>
              <RiskCharts output={out} />
            </Suspense>
            {out.drawdown_chart && (
              <ChartDataTable
                caption="Drawdown from the running peak by date"
                rows={out.drawdown_chart.dates.map((d, i) => ({ d, i }))}
                rowKey={(r) => r.d}
                columns={[
                  { key: 'd', header: 'Date', cell: (r) => formatDate(r.d) },
                  {
                    key: 'c',
                    header: `Close (${out.security.currency})`,
                    numeric: true,
                    cell: (r) => out.drawdown_chart?.close[r.i]?.toFixed(2) ?? 'n/a',
                  },
                  {
                    key: 'dd',
                    header: 'Drawdown',
                    numeric: true,
                    cell: (r) => {
                      const v = out.drawdown_chart?.drawdown[r.i]
                      return v === undefined ? 'n/a' : `${(v * 100).toFixed(2)}%`
                    },
                  },
                ]}
              />
            )}
            {dd && dd.max_drawdown !== null && (
              <p
                className="mt-2 text-xs text-slate-600 dark:text-slate-400"
                data-testid="drawdown-dates"
              >
                Peak {formatDate(dd.peak_date)} → trough {formatDate(dd.trough_date)} (
                {dd.peak_to_trough_days} trading days).{' '}
                {dd.recovered
                  ? `Recovered to the prior peak on ${formatDate(dd.recovery_date)}.`
                  : 'Not yet recovered to the prior peak within the period.'}
              </p>
            )}
            {out.benchmark.name && (
              <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                Benchmark: {out.benchmark.name}
              </p>
            )}
          </Card>

          <Card title="Risk metrics">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {CARDS.map((c) => (
                <MetricCard key={c.name} metric={byName.get(c.name)} title={c.title} />
              ))}
            </div>
          </Card>

          {out.financial_risks && out.financial_risks.length > 0 && (
            <Card title="Financial risks">
              <FinancialRisksPanel risks={out.financial_risks} />
            </Card>
          )}

          {out.sector_risks && (
            <Card title="Sector risks">
              <SectorRisksPanel sector={out.sector_risks} />
            </Card>
          )}

          <Card title={out.financial_risks ? 'Market and data flags' : 'Risk flags'}>
            <FlagsSection
              flags={
                out.financial_risks
                  ? out.risk_flags.filter(
                      (f) => f.category !== 'financial' && f.category !== 'sector',
                    )
                  : out.risk_flags
              }
            />
          </Card>

          <Card title="Conflicting findings across agents">
            <p className="mb-2 text-xs text-slate-600 dark:text-slate-400">
              Shown side by side and not resolved: each finding is valid for what it measures.
            </p>
            {out.conflicting_findings ? (
              <ConflictingFindingsPanel items={out.conflicting_findings} />
            ) : (
              <ConflictsTable output={out} />
            )}
          </Card>

          <Card title="Alternative scenarios">
            {out.scenarios.some((s) => s.kind) ? (
              <ScenarioCards scenarios={out.scenarios} />
            ) : out.scenarios.length === 0 ? (
              <p className="text-sm text-slate-600 dark:text-slate-400">
                No scenarios were generated.
              </p>
            ) : (
              <ul className="space-y-3">
                {out.scenarios.map((s) => (
                  <li key={s.title} data-testid="scenario">
                    <p className="text-sm font-medium">{s.title}</p>
                    <p className="text-sm text-slate-700 dark:text-slate-300">{s.description}</p>
                    <p className="text-xs text-slate-600 dark:text-slate-400">
                      Based on: {s.based_on.join(', ')} ·{' '}
                      {s.method === 'llm' ? 'AI-written' : 'Template'}
                    </p>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
              Scenarios are qualitative “what could matter” notes, without probabilities or price
              targets.
            </p>
          </Card>

          {out.uncertainty && (
            <Card title="What is known, uncertain and missing">
              <UncertaintyPanel
                uncertainty={out.uncertainty}
                issues={out.missing_or_outdated ?? []}
              />
            </Card>
          )}

          <Card title="Summary and limitations">
            <p className="text-sm" data-testid="risk-summary">
              {out.summary_text}
            </p>
            {out.limitations.length > 0 && (
              <>
                <h3 className="mt-3 text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
                  Limitations
                </h3>
                <ul
                  className="mt-1 list-disc pl-5 text-xs text-slate-600 dark:text-slate-400"
                  data-testid="limitations"
                >
                  {out.limitations.map((l) => (
                    <li key={l}>{l}</li>
                  ))}
                </ul>
              </>
            )}
            {Object.keys(out.agent_statuses).length > 0 && (
              <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
                Agent status:{' '}
                {Object.entries(out.agent_statuses)
                  .map(([k, v]) => `${k} ${v}`)
                  .join(' · ')}
              </p>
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
