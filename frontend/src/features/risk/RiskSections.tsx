/**
 * Module 6 sections of the Risk tab: overall level with its score breakdown, volatility vs
 * benchmark, maximum drawdown, financial risks by status, sector risks, conflicting findings,
 * hypothetical scenarios and the Known / Uncertain / Missing panel.
 * All numbers come from the Risk agent output; nothing is computed here except formatting.
 */
import type {
  ConflictingFinding,
  FinancialRisk,
  HistoricalVolatility,
  InformationIssue,
  MaximumDrawdown,
  OverallRisk,
  RiskItemStatus,
  Scenario,
  SectorRiskAssessment,
  Uncertainty,
  Severity,
  VolatilityLabel,
} from '@/api/agents'
import { Badge, type BadgeTone } from '@/components/ui/Badge'
import { formatDate, formatDateTime } from '@/lib/format'

const AGENT_LABEL: Record<string, string> = {
  fundamental: 'Fundamental',
  technical: 'Technical',
  news_sentiment: 'News & Sentiment',
  risk: 'Risk',
}

const LEVEL_TONE: Record<Severity | 'moderate' | VolatilityLabel, BadgeTone> = {
  high: 'danger',
  moderate: 'warning',
  medium: 'warning',
  low: 'success',
  'relatively high': 'danger',
  'relatively low': 'success',
}

const muted = 'text-xs text-slate-600 dark:text-slate-400'
const h3 = 'mb-2 text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400'

function pct(v: number | null | undefined, digits = 2): string {
  return v === null || v === undefined ? 'Not available' : `${v.toFixed(digits)}%`
}

export function OverallRiskPanel({ overall }: { overall: OverallRisk }) {
  return (
    <div data-testid="overall-risk">
      <div className="flex flex-wrap items-center gap-3">
        <Badge tone={LEVEL_TONE[overall.level]} className="px-3 py-1 text-sm">
          Overall historical risk: {overall.level}
        </Badge>
        <span className="text-sm tabular-nums">
          {overall.score} of {overall.max_score} points
        </span>
      </div>
      <table className="mt-3 w-full text-left text-sm">
        <caption className="sr-only">Score breakdown of the overall risk level</caption>
        <thead>
          <tr className={muted}>
            <th scope="col" className="py-1 pr-3">
              Component
            </th>
            <th scope="col" className="py-1 pr-3 text-right">
              Points
            </th>
            <th scope="col" className="py-1">
              Why
            </th>
          </tr>
        </thead>
        <tbody>
          {overall.score_breakdown.map((c) => (
            <tr key={c.name} className="border-t border-slate-100 dark:border-slate-800">
              <td className="py-1 pr-3">{c.name.replace(/_/g, ' ')}</td>
              <td className="py-1 pr-3 text-right tabular-nums">
                {c.points}/{c.max_points}
              </td>
              <td className="py-1 text-xs">{c.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className={`mt-2 ${muted}`}>Rule: {overall.rule}.</p>
      {overall.summary && (
        <p className="mt-3 text-sm" data-testid="overall-summary">
          {overall.summary}
          <span className={`ml-2 ${muted}`}>
            ({overall.summary_method === 'llm' ? 'AI-written from the numbers above' : 'Template'})
          </span>
        </p>
      )}
    </div>
  )
}

export function VolatilityPanel({ hv }: { hv: HistoricalVolatility }) {
  if (!hv.available)
    return (
      <p className="text-sm">Not available: {hv.reason ?? 'volatility could not be computed'}</p>
    )
  return (
    <div data-testid="volatility-panel" className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-xl font-bold tabular-nums">{pct(hv.annualised_hv)}</span>
        <span className={muted}>annualised, {hv.n_returns} daily log returns</span>
        {hv.label ? <Badge tone={LEVEL_TONE[hv.label]}>{hv.label}</Badge> : <Badge>No label</Badge>}
      </div>
      <p className="text-sm">
        {hv.label_basis === 'benchmark'
          ? `Compared with ${hv.benchmark_name ?? 'the benchmark'} over the same dates: ${pct(hv.benchmark_hv)}.`
          : hv.label_basis === 'own_history'
            ? `Benchmark not available (${hv.benchmark_reason ?? 'no data'}); compared with the stock's own 1-year median rolling volatility: ${pct(hv.own_median_hv)}.`
            : hv.label_reason}
      </p>
      <p className={muted}>{hv.label_reason}</p>
      <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
        <div>
          <dt className={muted}>20-day rolling</dt>
          <dd className="tabular-nums">{pct(hv.rolling_20d)}</dd>
        </div>
        <div>
          <dt className={muted}>60-day rolling</dt>
          <dd className="tabular-nums">{pct(hv.rolling_60d)}</dd>
        </div>
        <div>
          <dt className={muted}>Daily std (log)</dt>
          <dd className="tabular-nums">
            {hv.daily_std === null ? 'Not available' : `${(hv.daily_std * 100).toFixed(3)}%`}
          </dd>
        </div>
        <div>
          <dt className={muted}>Annualised (simple returns)</dt>
          <dd className="tabular-nums">{pct(hv.annualised_hv_simple)}</dd>
        </div>
      </dl>
      {hv.period_start && hv.period_end && (
        <p className={muted}>
          Period {formatDate(hv.period_start)} to {formatDate(hv.period_end)}.
        </p>
      )}
    </div>
  )
}

export function DrawdownCard({ md, currency }: { md: MaximumDrawdown; currency: string }) {
  if (!md.available) return <p className="text-sm">Not available: {md.reason}</p>
  return (
    <div data-testid="mdd-card" className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-xl font-bold tabular-nums">{pct(md.max_drawdown_pct)}</span>
        {md.downside_risk_level && (
          <Badge tone={LEVEL_TONE[md.downside_risk_level]}>
            Historical downside risk: {md.downside_risk_level}
          </Badge>
        )}
      </div>
      <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-3">
        <div>
          <dt className={muted}>Peak</dt>
          <dd>
            {formatDate(md.peak_date)} · {md.peak_price?.toFixed(2)} {currency}
          </dd>
        </div>
        <div>
          <dt className={muted}>Trough</dt>
          <dd>
            {formatDate(md.trough_date)} · {md.trough_price?.toFixed(2)} {currency}
          </dd>
        </div>
        <div>
          <dt className={muted}>Recovery</dt>
          <dd data-testid="mdd-recovery">
            {md.recovery_date ? formatDate(md.recovery_date) : (md.recovery_status ?? 'n/a')}
          </dd>
        </div>
      </dl>
      <p className={muted}>
        Duration {md.drawdown_duration_days ?? 'n/a'} calendar days · current drawdown from the
        period high {pct(md.current_drawdown_pct)} · basis: {md.price_basis}. MDD % = (Trough −
        Previous Peak) / Previous Peak × 100.
      </p>
    </div>
  )
}

const STATUS_GROUPS: { status: RiskItemStatus; title: string; tone: BadgeTone }[] = [
  { status: 'identified', title: 'Identified', tone: 'danger' },
  { status: 'cannot_confirm', title: 'Cannot confirm', tone: 'info' },
  { status: 'not_identified', title: 'Not identified', tone: 'success' },
]

export function FinancialRisksPanel({ risks }: { risks: FinancialRisk[] }) {
  return (
    <div className="space-y-4" data-testid="financial-risks">
      {STATUS_GROUPS.map((g) => {
        const list = risks.filter((r) => r.status === g.status)
        if (list.length === 0) return null
        return (
          <section key={g.status} aria-label={g.title}>
            <h3 className={h3}>
              {g.title} ({list.length})
            </h3>
            <ul className="space-y-2">
              {list.map((r) => (
                <li
                  key={r.id}
                  data-testid={`fin-${r.id}`}
                  className="rounded-lg border border-slate-200 p-3 dark:border-slate-800"
                >
                  <p className="text-sm font-medium">
                    {r.name} <Badge tone={g.tone}>{g.title}</Badge>
                    {r.severity && (
                      <Badge tone={LEVEL_TONE[r.severity]} className="ml-1">
                        {r.severity}
                      </Badge>
                    )}
                  </p>
                  <p className="mt-1 text-sm text-slate-700 dark:text-slate-300">{r.reason}</p>
                  {r.evidence.length > 0 && (
                    <details className={`mt-1 ${muted}`}>
                      <summary>Evidence ({r.evidence.length})</summary>
                      <ul className="mt-1 list-disc pl-5">
                        {r.evidence.map((e, i) => (
                          <li key={`${e.metric}-${i}`}>
                            {e.metric.replace(/_/g, ' ')}:{' '}
                            {typeof e.value === 'number'
                              ? e.value.toLocaleString()
                              : (e.value ?? 'n/a')}
                            {e.period && ` (${e.period})`}
                            {e.source && ` · ${e.source}`}
                            {e.retrieved_at && `, retrieved ${formatDateTime(e.retrieved_at)}`}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )
      })}
    </div>
  )
}

export function SectorRisksPanel({ sector }: { sector: SectorRiskAssessment }) {
  if (!sector.available)
    return <p className="text-sm">{sector.reason ?? 'Sector not available.'}</p>
  return (
    <div data-testid="sector-risks">
      <p className={`mb-2 ${muted}`}>
        Sector profile: {sector.matched_profile ?? sector.sector}. “General consideration” items
        apply to the sector as a whole and are not company-specific evidence.
      </p>
      <ul className="space-y-2">
        {sector.items.map((s) => {
          const supported = s.status === 'supported_by_news'
          return (
            <li key={s.id} className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
              <p className="text-sm font-medium capitalize">
                {s.category}{' '}
                <Badge tone={supported ? 'warning' : 'neutral'}>
                  {supported ? 'Supported by news' : 'General consideration'}
                </Badge>
              </p>
              <p className="mt-1 text-sm text-slate-700 dark:text-slate-300">{s.theme}</p>
              {s.articles.length > 0 && (
                <ul className={`mt-1 list-disc pl-5 ${muted}`}>
                  {s.articles.map((a) => (
                    <li key={a.url}>
                      <a href={a.url} target="_blank" rel="noreferrer" className="underline">
                        {a.title}
                      </a>
                      {a.source_name && ` · ${a.source_name}`} (matched on {a.matched_on})
                    </li>
                  ))}
                </ul>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

export function ConflictingFindingsPanel({ items }: { items: ConflictingFinding[] }) {
  if (items.length === 0)
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        No conflicting findings were detected.
      </p>
    )
  return (
    <ul className="space-y-3" data-testid="conflicting-findings">
      {items.map((c) => (
        <li key={c.id} className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
          <p className="text-sm font-medium">
            {c.topic}{' '}
            <Badge tone={c.type === 'contradiction' ? 'danger' : 'info'}>
              {c.type === 'contradiction' ? 'Contradiction' : 'Divergent signals'}
            </Badge>
          </p>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {[c.finding_a, c.finding_b].map((f, i) => (
              <div key={i} className="rounded-md bg-slate-50 p-2 text-sm dark:bg-slate-800/60">
                <p className={muted}>
                  Finding {i === 0 ? 'A' : 'B'} ({AGENT_LABEL[f.agent] ?? f.agent})
                </p>
                <p>{f.statement}</p>
              </div>
            ))}
          </div>
          <p className={`mt-2 ${muted}`}>Why it matters: {c.why_it_matters}</p>
          <p className={`mt-1 italic ${muted}`}>{c.note}</p>
        </li>
      ))}
    </ul>
  )
}

const SCENARIO_TONE: Record<NonNullable<Scenario['kind']>, BadgeTone> = {
  positive: 'success',
  negative: 'danger',
  uncertain: 'warning',
}

export function ScenarioCards({ scenarios }: { scenarios: Scenario[] }) {
  return (
    <div className="grid gap-3 md:grid-cols-3" data-testid="scenario-cards">
      {scenarios.map((s) => (
        <article
          key={s.title}
          data-testid="scenario"
          className="rounded-lg border border-slate-200 p-3 dark:border-slate-800"
        >
          <p className="text-sm font-medium">
            {s.title} {s.kind && <Badge tone={SCENARIO_TONE[s.kind]}>{s.kind}</Badge>}
          </p>
          <p className="mt-1 text-xs font-semibold text-amber-800 dark:text-amber-200">
            {s.label ?? 'Hypothetical scenario, not a forecast.'}
          </p>
          <p className="mt-2 text-sm text-slate-700 dark:text-slate-300">{s.description}</p>
          {s.drivers && s.drivers.length > 0 && (
            <details className={`mt-2 ${muted}`}>
              <summary>Drivers ({s.drivers.length})</summary>
              <ul className="mt-1 list-disc pl-5">
                {s.drivers.map((d) => (
                  <li key={`${d.source_id}-${d.text}`}>
                    {d.text} — <span className="italic">{d.evidence}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <p className={`mt-2 ${muted}`}>
            {s.method === 'llm' ? 'AI-written from the drivers' : 'Template'}
          </p>
        </article>
      ))}
    </div>
  )
}

export function UncertaintyPanel({
  uncertainty,
  issues,
}: {
  uncertainty: Uncertainty
  issues: InformationIssue[]
}) {
  const cols: { title: string; items: string[]; testid: string }[] = [
    { title: 'Known', items: uncertainty.known, testid: 'known' },
    { title: 'Uncertain', items: uncertainty.uncertain, testid: 'uncertain' },
    { title: 'Missing or outdated', items: uncertainty.missing, testid: 'missing' },
  ]
  return (
    <div>
      <div className="grid gap-4 md:grid-cols-3" data-testid="uncertainty-panel">
        {cols.map((c) => (
          <section key={c.title} aria-label={c.title} data-testid={`col-${c.testid}`}>
            <h3 className={h3}>
              {c.title} ({c.items.length})
            </h3>
            {c.items.length === 0 ? (
              <p className={muted}>Nothing listed.</p>
            ) : (
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {c.items.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            )}
          </section>
        ))}
      </div>
      {issues.some((i) => i.evidence.length > 0) && (
        <details className={`mt-3 ${muted}`}>
          <summary>Details of missing or outdated items</summary>
          <ul className="mt-1 list-disc pl-5">
            {issues
              .filter((i) => i.evidence.length > 0)
              .map((i) => (
                <li key={i.id}>
                  {i.title}: {i.evidence.join('; ')}
                </li>
              ))}
          </ul>
        </details>
      )}
    </div>
  )
}
