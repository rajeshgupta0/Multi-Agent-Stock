import { useOnline } from '@/hooks/useOnline'

/** Shown while the browser reports no network connection. */
export function OfflineBanner() {
  const online = useOnline()
  if (online) return null
  return (
    <div
      role="status"
      className="sticky top-0 z-50 bg-amber-100 px-4 py-2 text-center text-sm font-medium text-amber-900 dark:bg-amber-900 dark:text-amber-50"
    >
      You are offline. Data shown may be out of date, and new searches or research runs will not
      work until the connection returns.
    </div>
  )
}
