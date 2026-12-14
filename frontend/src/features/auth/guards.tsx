import type { ReactNode } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'

import { Spinner } from '@/components/ui/Button'
import { useAuthStore } from '@/store/auth'

function FullPageSpinner() {
  return (
    <div className="flex min-h-[50vh] items-center justify-center text-brand-700">
      <Spinner label="Restoring your session" />
    </div>
  )
}

/** Renders children only for signed-in users; otherwise redirects to /login. */
export function RequireAuth({ children }: { children?: ReactNode }) {
  const status = useAuthStore((s) => s.status)
  const location = useLocation()
  if (status === 'idle' || status === 'restoring') return <FullPageSpinner />
  if (status !== 'authenticated') {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  return children ?? <Outlet />
}

/** Sends signed-in users away from /login and /register. */
export function GuestOnly({ children }: { children?: ReactNode }) {
  const status = useAuthStore((s) => s.status)
  const location = useLocation()
  if (status === 'idle' || status === 'restoring') return <FullPageSpinner />
  if (status === 'authenticated') {
    const from = (location.state as { from?: unknown } | null)?.from
    const target = typeof from === 'string' && from.startsWith('/') ? from : '/workspace'
    return <Navigate to={target} replace />
  }
  return children ?? <Outlet />
}
