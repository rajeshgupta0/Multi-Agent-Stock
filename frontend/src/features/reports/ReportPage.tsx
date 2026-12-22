import { Link, useNavigate, useParams } from 'react-router-dom'

import { ReportViewer } from './ReportViewer'

export function ReportPage() {
  const { reportId = '' } = useParams()
  const navigate = useNavigate()
  return (
    <div className="space-y-4">
      <h1 className="sr-only">Research report</h1>
      <Link
        to="/reports"
        className="text-sm font-medium text-brand-700 hover:underline print:hidden dark:text-brand-50"
      >
        ← Reports
      </Link>
      <ReportViewer
        reportId={reportId}
        onRegenerated={(id) => navigate(`/reports/${id}`, { replace: true })}
      />
    </div>
  )
}
