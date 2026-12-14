import { Link } from 'react-router-dom'

import { ThemeToggle } from '@/components/ui/ThemeToggle'
import { APP_NAME } from '@/lib/constants'
import { useAuthStore } from '@/store/auth'

export function Logo() {
  return (
    <Link
      to="/"
      className="flex items-center gap-2 text-lg font-semibold text-brand-700 dark:text-brand-50"
    >
      <img src="/favicon.svg" alt="" className="h-6 w-6" />
      {APP_NAME}
    </Link>
  )
}

const linkClass =
  'rounded-md px-3 py-1.5 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600'

/** Public pages' header (landing, login, register). */
export function TopNav() {
  const status = useAuthStore((s) => s.status)
  return (
    <header className="border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
      <nav
        aria-label="Main"
        className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4"
      >
        <Logo />
        <div className="flex items-center gap-1 sm:gap-2">
          <ThemeToggle />
          {status === 'authenticated' ? (
            <Link to="/workspace" className={`${linkClass} bg-brand-700 text-white`}>
              Open workspace
            </Link>
          ) : (
            <>
              <Link
                to="/login"
                className={`${linkClass} text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800`}
              >
                Sign in
              </Link>
              <Link
                to="/register"
                className={`${linkClass} bg-brand-700 text-white hover:bg-brand-900`}
              >
                Create account
              </Link>
            </>
          )}
        </div>
      </nav>
    </header>
  )
}
