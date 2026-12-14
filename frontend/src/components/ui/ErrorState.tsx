import { serverErrorMessage } from '@/lib/errors'

import { Button } from './Button'

export function ErrorState({
  error,
  fallback = 'Something went wrong.',
  onRetry,
}: {
  error: unknown
  fallback?: string
  onRetry?: () => void
}) {
  return (
    <div
      role="alert"
      className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900 dark:border-red-900 dark:bg-red-950/50 dark:text-red-100"
    >
      <p>{serverErrorMessage(error, fallback)}</p>
      {onRetry && (
        <Button variant="secondary" className="mt-3 px-3 py-1.5" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  )
}
