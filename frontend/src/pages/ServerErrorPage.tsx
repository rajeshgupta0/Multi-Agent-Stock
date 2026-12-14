import { Link, isRouteErrorResponse, useRouteError } from 'react-router-dom'

import { Button } from '@/components/ui/Button'

import { NotFoundPage } from './NotFoundPage'

export function ServerErrorView({ onRetry }: { onRetry?: () => void }) {
  return (
    <div role="alert" className="mx-auto max-w-md space-y-4 py-16 text-center">
      <p className="text-sm font-semibold text-brand-700 dark:text-brand-50">500</p>
      <h1 className="text-2xl font-bold">Something went wrong</h1>
      <p className="text-slate-600 dark:text-slate-300">
        An unexpected error occurred while showing this page. Your data has not been changed.
      </p>
      <div className="flex justify-center gap-3">
        {onRetry && (
          <Button variant="secondary" onClick={onRetry}>
            Try again
          </Button>
        )}
        <Link
          to="/"
          reloadDocument
          className="inline-flex items-center rounded-md px-4 py-2 font-medium text-brand-700 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:text-brand-50"
        >
          Back to home
        </Link>
      </div>
    </div>
  )
}

/** /500 route, and the router's errorElement (loader/render errors and unknown routes). */
export function ServerErrorPage() {
  return (
    <main id="main" className="px-4">
      <ServerErrorView onRetry={() => window.location.reload()} />
    </main>
  )
}

export function RouteErrorPage() {
  const error = useRouteError()
  if (isRouteErrorResponse(error) && error.status === 404) {
    return (
      <main id="main" className="px-4">
        <NotFoundPage />
      </main>
    )
  }
  console.error('Route error', error)
  return <ServerErrorPage />
}
