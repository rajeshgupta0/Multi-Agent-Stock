import { useQuery } from '@tanstack/react-query'

import {
  getReport,
  reportKey,
  type ReportDocument,
  type ReportSection,
  type ReportStatement,
  type SectionStatus,
} from '@/api/reports'
import { Alert } from '@/components/ui/Alert'
import { Badge, type BadgeTone } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ErrorState } from '@/components/ui/ErrorState'
import { Skeleton } from '@/components/ui/Skeleton'
import { Table } from '@/components/ui/Table'
import { ConflictList } from '@/features/research/ConflictList'
import { formatDateTime } from '@/lib/format'

import { DownloadButtons } from './DownloadButtons'
import { useRegenerateReport } from './useRegenerateReport'

const STATUS: Record<SectionStatus, { label: string; tone: BadgeTone }> = {
  complete: { label: 'Complete', tone: 'success' },
  partial: { label: 'Partial', tone: 'warning' },
  unavailable: { label: 'Not available', tone: 'danger' },
}
const LINK =
  'text-brand-700 underline focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:text-brand-50'
const sourceAnchor = (n: number) => `source-${n}`

function Citations({ ids, numbers }: { ids: string[]; numbers: Map<string, number> }) {
  const found = [...new Set(ids.flatMap((id) => numbers.get(id) ?? []))].sort((a, b) => a - b)
  return (
    <>
      {found.map((n) => (
        <a
          key={n}
          href={`#${sourceAnchor(n)}`}
          aria-label={`Source ${n}`}
          className={`ml-1 text-xs ${LINK}`}
          onClick={(e) => {
            const target = document.getElementById(sourceAnchor(n))
            if (!target) return
            e.preventDefault() // keep the page's own ?tab= URL
            target.scrollIntoView({ block: 'center' })
            target.focus({ preventScroll: true })
          }}
        >
          [{n}]
        </a>
      ))}
    </>
  )
}

function byTopic(statements: ReportStatement[]): [string, ReportStatement[]][] {
  const groups = new Map<string, ReportStatement[]>()
  for (const s of statements) groups.set(s.topic, [...(groups.get(s.topic) ?? []), s])
  return [...groups]
}

function SectionView({
  section: s,
  numbers,
}: {
  section: ReportSection
  numbers: Map<string, number>
}) {
  const status = STATUS[s.status]
  return (
    <section aria-labelledby={`report-${s.id}`} data-testid={`section-${s.id}`}>
      <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 pb-1 dark:border-slate-800">
        <h2 id={`report-${s.id}`} className="text-lg font-semibold">
          {s.title}
        </h2>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      {s.unavailable_reason && (
        <p className="mt-2 text-sm text-slate-700 dark:text-slate-300">
          {s.status === 'unavailable' ? 'Not available: ' : 'Missing: '}
          {s.unavailable_reason}
        </p>
      )}
      {s.explanation && <p className="mt-3 text-sm leading-relaxed">{s.explanation}</p>}
      <div className="mt-3 space-y-3">
        {byTopic(s.statements).map(([topic, items]) => (
          <div key={topic}>
            {topic && <h3 className="text-sm font-semibold">{topic}</h3>}
            <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
              {items.map((st, i) => (
                <li key={i}>
                  {st.text}
                  <Citations ids={st.source_ids} numbers={numbers} />
                </li>
              ))}
            </ul>
          </div>
        ))}
        {s.tables.map((t) => (
          <div key={t.title}>
            <Table
              caption={t.title}
              rows={t.rows}
              rowKey={(_, i) => String(i)}
              columns={t.columns.map((header, i) => ({
                key: header,
                header,
                numeric: t.rows.some((r) => typeof r[i] === 'object'),
                cell: (row: ReportSection['tables'][number]['rows'][number]) => {
                  const c = row[i]
                  return typeof c === 'object' ? c.display : (c ?? '')
                },
              }))}
            />
            {t.note && <p className="text-xs text-slate-600 dark:text-slate-400">{t.note}</p>}
          </div>
        ))}
        {s.charts.length > 0 && (
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Charts in the PDF:{' '}
            {s.charts
              .map((c) => (c.rendered ? c.title : `${c.title} (not available: ${c.reason})`))
              .join('; ')}
            .
          </p>
        )}
        {s.news.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold">Recent news</h3>
            <ul className="mt-1 space-y-2">
              {s.news.map((n) => (
                <li key={n.url} className="text-sm">
                  <a href={n.url} target="_blank" rel="noopener noreferrer" className={LINK}>
                    {n.headline}
                  </a>
                  <Citations ids={[n.source_id]} numbers={numbers} />
                  <p className="text-xs text-slate-600 dark:text-slate-400">
                    {n.source_name} ·{' '}
                    {n.published_at
                      ? formatDateTime(n.published_at)
                      : 'publication date not available'}{' '}
                    · sentiment: {n.sentiment ?? 'not available'}
                  </p>
                  <p>{n.summary}</p>
                </li>
              ))}
            </ul>
          </div>
        )}
        {s.conflicts.length > 0 && (
          <ConflictList
            items={s.conflicts.map((c, i) => ({
              key: `${c.topic}-${i}`,
              type: c.type,
              sides: c.sides,
              why: c.why_it_matters,
            }))}
          />
        )}
      </div>
    </section>
  )
}

function Sources({ report }: { report: ReportDocument }) {
  return (
    <div>
      <h3 className="text-sm font-semibold">Sources</h3>
      <ol className="mt-1 space-y-1 text-sm">
        {report.sources.map((s) => (
          <li
            key={s.source_id}
            id={sourceAnchor(s.number)}
            tabIndex={-1}
            className="rounded px-1 target:bg-amber-100 focus:bg-amber-100 focus:outline-none dark:target:bg-amber-900/40 dark:focus:bg-amber-900/40"
          >
            [{s.number}]{' '}
            {s.url ? (
              <a href={s.url} target="_blank" rel="noopener noreferrer" className={LINK}>
                {s.title}
              </a>
            ) : (
              <>{s.title} (no link)</>
            )}
            <span className="text-xs text-slate-600 dark:text-slate-400">
              {' '}
              · {s.source_name}
              {s.published_at && <> · published {formatDateTime(s.published_at)}</>} · retrieved{' '}
              {formatDateTime(s.retrieved_at)}
            </span>
          </li>
        ))}
      </ol>
    </div>
  )
}

/** Shown when a task has no usable report: it failed, or the task is older than reports. */
export function MissingReport({
  taskId,
  reason,
  onRegenerated,
}: {
  taskId: string
  reason: string | null
  onRegenerated?: ((reportId: string) => void) | undefined
}) {
  const regenerate = useRegenerateReport(taskId, onRegenerated)
  return (
    <div className="space-y-3" data-testid="missing-report">
      <Alert kind={reason ? 'error' : 'info'}>
        {reason
          ? `The report could not be generated: ${reason}. The analysis results are kept.`
          : 'This run has no report yet.'}
      </Alert>
      <Button loading={regenerate.isPending} onClick={() => regenerate.mutate()}>
        {reason ? 'Regenerate report' : 'Generate report'}
      </Button>
    </div>
  )
}

/** The stored report, section by section. */
export function ReportViewer({
  reportId,
  onRegenerated,
}: {
  reportId: string
  onRegenerated?: ((reportId: string) => void) | undefined
}) {
  const query = useQuery({
    queryKey: reportKey(reportId),
    queryFn: () => getReport(reportId),
    staleTime: Infinity, // a stored version never changes
    retry: false,
  })
  const regenerate = useRegenerateReport(query.data?.task_id ?? '', onRegenerated)

  if (query.isPending) return <Skeleton className="h-96 w-full" label="Loading the report" />
  if (query.isError) {
    return (
      <ErrorState
        error={query.error}
        fallback="The report could not be loaded."
        onRetry={() => void query.refetch()}
      />
    )
  }
  const { report, security, task_id: taskId, generated_at: generatedAt } = query.data
  if (!report) {
    return (
      <MissingReport
        taskId={taskId}
        reason={query.data.error ?? 'unknown error'}
        onRegenerated={onRegenerated}
      />
    )
  }
  const numbers = new Map(report.sources.map((s) => [s.source_id, s.number]))
  const m = report.meta
  return (
    <article aria-label={`Research report for ${security.symbol}`} className="space-y-8">
      <div className="space-y-3">
        <div className="flex flex-wrap gap-2 print:hidden">
          <DownloadButtons taskId={taskId} security={security} generatedAt={generatedAt} />
          <Button
            variant="secondary"
            className="px-3 py-1.5"
            loading={regenerate.isPending}
            onClick={() => regenerate.mutate()}
          >
            Regenerate report
          </Button>
          <Button variant="secondary" className="px-3 py-1.5" onClick={() => window.print()}>
            Print
          </Button>
        </div>
        {!query.data.pdf_available && (
          <Alert kind="info">
            {query.data.error ?? 'The PDF is not available'}. Markdown and Print still work.
          </Alert>
        )}
        <h2 className="text-xl font-bold">{report.title}</h2>
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3" data-testid="report-meta">
          {[
            ['Report generated', formatDateTime(m.generated_at)],
            ['Analysis period', m.analysis_period],
            [
              'Data retrieved',
              m.data_retrieved_from && m.data_retrieved_to
                ? `${formatDateTime(m.data_retrieved_from)} to ${formatDateTime(m.data_retrieved_to)}`
                : 'Not available',
            ],
            [
              'Sections complete',
              `${report.sections.filter((s) => s.status === 'complete').length} of ${report.sections.length}`,
            ],
            ['Statements with a source', `${Math.floor(report.citation_coverage * 100)}%`],
            ['Version', String(query.data.version)],
          ].map(([term, value]) => (
            <div key={term}>
              <dt className="text-xs text-slate-600 dark:text-slate-400">{term}</dt>
              <dd className="font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        <p role="note" className="text-sm font-medium">
          {report.disclaimer}
        </p>
      </div>

      <section aria-labelledby="report-summary">
        <h2
          id="report-summary"
          className="border-b border-slate-200 pb-1 text-lg font-semibold dark:border-slate-800"
        >
          Executive Summary
        </h2>
        <p className="mt-3 text-sm leading-relaxed">{report.executive_summary}</p>
      </section>

      {report.sections.map((s) => (
        <SectionView key={s.id} section={s} numbers={numbers} />
      ))}
      <Sources report={report} />
    </article>
  )
}
