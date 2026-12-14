import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import { getHealth } from '@/api/health'
import { DISCLAIMER } from '@/lib/constants'

function ApiStatus() {
  const { data, isError, isPending } = useQuery({
    queryKey: ['health'],
    queryFn: getHealth,
    retry: false,
  })
  let label = 'checking…'
  if (isError) label = 'unreachable'
  else if (!isPending) label = data.db === 'ok' ? `ok (v${data.version})` : 'database down'
  return <span className="text-slate-600 dark:text-slate-300">API: {label}</span>
}

export function Footer() {
  return (
    <footer className="border-t border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
      <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-4 text-xs text-slate-600 sm:flex-row dark:text-slate-300 sm:items-center sm:justify-between">
        <p role="note" className="font-medium text-slate-600 dark:text-slate-300">
          {DISCLAIMER}
        </p>
        <div className="flex items-center gap-4">
          <nav aria-label="Footer" className="flex gap-3">
            <Link className="text-brand-700 hover:underline dark:text-brand-50" to="/glossary">
              Glossary
            </Link>
            <Link className="text-brand-700 hover:underline dark:text-brand-50" to="/about">
              Methodology
            </Link>
          </nav>
          <ApiStatus />
        </div>
      </div>
    </footer>
  )
}
