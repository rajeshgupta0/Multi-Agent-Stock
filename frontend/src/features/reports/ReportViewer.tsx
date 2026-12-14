import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'

import { ApiError } from '@/api/client'
import {
  REPORT_FORMATS,
  downloadReport,
  getReportHtml,
  reportHtmlKey,
  type ReportFormat,
} from '@/api/reports'
import { Alert } from '@/components/ui/Alert'
import { Button, Spinner } from '@/components/ui/Button'
import { serverErrorMessage } from '@/lib/errors'
import { toast } from '@/store/toast'

export function DownloadButtons({ taskId, symbol }: { taskId: string; symbol: string }) {
  const [busy, setBusy] = useState<ReportFormat | null>(null)
  async function download(format: ReportFormat) {
    setBusy(format)
    try {
      await downloadReport(taskId, format, symbol)
    } catch (error) {
      toast.error(
        serverErrorMessage(error, `Could not download the ${format.toUpperCase()} report.`),
      )
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label={`Download the ${symbol} report`}>
      {REPORT_FORMATS.map((f) => (
        <Button
          key={f.id}
          variant="secondary"
          className="px-3 py-1.5"
          loading={busy === f.id}
          disabled={busy !== null && busy !== f.id}
          onClick={() => void download(f.id)}
          aria-label={`Download ${f.label} report for ${symbol}`}
        >
          {f.label}
        </Button>
      ))}
    </div>
  )
}

/** In-app preview of the HTML report: a sandboxed iframe (no scripts) with Print. */
export function ReportViewer({ taskId, symbol }: { taskId: string; symbol: string }) {
  const frame = useRef<HTMLIFrameElement>(null)
  const html = useQuery({
    queryKey: reportHtmlKey(taskId),
    queryFn: () => getReportHtml(taskId),
    staleTime: Infinity,
    retry: false,
  })

  const notReady = html.error instanceof ApiError && html.error.code === 'REPORT_NOT_READY'
  return (
    <section aria-label={`Report for ${symbol}`} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <DownloadButtons taskId={taskId} symbol={symbol} />
        <Button
          variant="primary"
          disabled={!html.data}
          onClick={() => frame.current?.contentWindow?.print()}
        >
          Print
        </Button>
      </div>
      {html.isPending ? (
        <p className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          <Spinner /> Generating the report…
        </p>
      ) : html.isError ? (
        <Alert kind={notReady ? 'info' : 'error'}>
          {serverErrorMessage(html.error, 'The report could not be generated.')}
        </Alert>
      ) : (
        <iframe
          ref={frame}
          title={`Research report for ${symbol}`}
          srcDoc={html.data}
          sandbox="allow-same-origin allow-modals allow-popups allow-popups-to-escape-sandbox"
          className="h-[75vh] w-full rounded-lg border border-slate-200 bg-white dark:border-slate-700"
        />
      )}
    </section>
  )
}
