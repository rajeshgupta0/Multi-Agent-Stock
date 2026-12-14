import { Suspense } from 'react'
import { Outlet } from 'react-router-dom'

import { RouteFallback } from '@/components/RouteFallback'

import { Footer } from './Footer'
import { TopNav } from './TopNav'

/** Public pages: landing, login, register, 404. */
export function AppLayout() {
  return (
    <div className="flex min-h-screen flex-col">
      <TopNav />
      <main
        id="main"
        tabIndex={-1}
        className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 focus:outline-none"
      >
        <Suspense fallback={<RouteFallback />}>
          <Outlet />
        </Suspense>
      </main>
      <Footer />
    </div>
  )
}
