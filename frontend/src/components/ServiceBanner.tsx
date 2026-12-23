import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'

import { getHealth } from '@/api/health'
import { useOnline } from '@/hooks/useOnline'
import { useServiceStore } from '@/store/service'

const TEXT = {
  unreachable:
    'The StockSage server cannot be reached. Retrying automatically; what you already see stays available.',
  database:
    'StockSage cannot reach its database right now. Retrying automatically; please try again in a minute.',
}

/** Shown while the backend is down, and removed by itself once the health check passes. */
export function ServiceBanner() {
  const online = useOnline()
  const problem = useServiceStore((s) => s.problem)
  const setProblem = useServiceStore((s) => s.setProblem)
  const { data } = useQuery({
    queryKey: ['health', 'recovery'],
    queryFn: getHealth,
    enabled: online && problem !== null,
    refetchInterval: 5_000,
    retry: false,
    gcTime: 0,
  })
  useEffect(() => {
    if (data) setProblem(data.db === 'ok' ? null : 'database')
  }, [data, setProblem])

  if (!online || problem === null) return null // OfflineBanner covers a lost connection
  return (
    <div
      role="alert"
      className="sticky top-0 z-50 bg-red-100 px-4 py-2 text-center text-sm font-medium text-red-900 dark:bg-red-900 dark:text-red-50"
    >
      {TEXT[problem]}
    </div>
  )
}
