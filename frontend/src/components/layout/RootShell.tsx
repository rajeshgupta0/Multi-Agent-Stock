import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

import { restoreSession } from '@/api/auth'
import { setSessionExpiredHandler } from '@/api/client'
import { ErrorBoundary } from '@/components/ErrorBoundary'
import { OfflineBanner } from '@/components/OfflineBanner'
import { Toaster } from '@/components/ui/Toaster'
import { toast } from '@/store/toast'

/** Top-level route element: restores the session once and handles session expiry. */
export function RootShell() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { pathname } = useLocation()

  useEffect(() => {
    setSessionExpiredHandler(() => {
      queryClient.clear()
      toast.error('Session expired. Please sign in again.')
      navigate('/login', { replace: true })
    })
    void restoreSession()
  }, [navigate, queryClient])

  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:shadow dark:focus:bg-slate-800"
      >
        Skip to content
      </a>
      <OfflineBanner />
      <ErrorBoundary resetKey={pathname}>
        <Outlet />
      </ErrorBoundary>
      <Toaster />
    </>
  )
}
