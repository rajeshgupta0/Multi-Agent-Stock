import { useState } from 'react'

import { DOWNLOADS, downloadReport, reportFilename, type ReportFormat } from '@/api/reports'
import { Button } from '@/components/ui/Button'
import { serverErrorMessage } from '@/lib/errors'
import { toast } from '@/store/toast'
import type { SecuritySummary } from '@/types/api'

export function DownloadButtons({
  taskId,
  security,
  generatedAt,
  compact = false,
}: {
  taskId: string
  security: SecuritySummary
  generatedAt: string
  compact?: boolean
}) {
  const [busy, setBusy] = useState<ReportFormat | null>(null)
  async function download(format: ReportFormat, label: string) {
    setBusy(format)
    try {
      await downloadReport(taskId, format, reportFilename(security, generatedAt, format))
    } catch (error) {
      toast.error(serverErrorMessage(error, `Could not download the ${label} report.`))
    } finally {
      setBusy(null)
    }
  }
  return (
    <div
      className="flex flex-wrap gap-2"
      role="group"
      aria-label={`Download the ${security.symbol} report`}
    >
      {DOWNLOADS.map((f) => (
        <Button
          key={f.id}
          variant="secondary"
          className={compact ? 'px-2 py-1 text-xs' : 'px-3 py-1.5'}
          loading={busy === f.id}
          disabled={busy !== null && busy !== f.id}
          onClick={() => void download(f.id, f.label)}
          aria-label={`Download ${f.label} report for ${security.symbol}`}
        >
          {compact ? f.label : `Download ${f.label}`}
        </Button>
      ))}
    </div>
  )
}
