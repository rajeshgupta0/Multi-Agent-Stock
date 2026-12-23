import { Suspense, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'

import { ThemeToggle } from '@/components/ui/ThemeToggle'
import { RouteFallback } from '@/components/RouteFallback'
import { GlobalSearch } from '@/features/search/GlobalSearch'
import { OnboardingModal } from '@/features/settings/OnboardingModal'

import { Footer } from './Footer'
import { Logo } from './TopNav'
import { UserMenu } from './UserMenu'

const NAV = [
  { to: '/workspace', label: 'Dashboard', end: true },
  { to: '/watchlist', label: 'Watchlist' },
  { to: '/compare', label: 'Compare' },
  { to: '/research', label: 'Research History' },
  { to: '/reports', label: 'Reports' },
  { to: '/glossary', label: 'Glossary' },
  { to: '/about', label: 'Methodology' },
  { to: '/settings', label: 'Settings' },
] as const

function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <ul className="space-y-1">
      {NAV.map((item) => (
        <li key={item.to}>
          <NavLink
            to={item.to}
            end={'end' in item ? item.end : false}
            onClick={onNavigate}
            className={({ isActive }) =>
              `block rounded-md px-3 py-2 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 ${
                isActive
                  ? 'bg-brand-50 text-brand-900 dark:bg-brand-900/40 dark:text-brand-50'
                  : 'text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
              }`
            }
          >
            {item.label}
          </NavLink>
        </li>
      ))}
    </ul>
  )
}

export function WorkspaceLayout() {
  const [mobileOpen, setMobileOpen] = useState(false)
  // The workspace home has its own large search box; avoid two on one page.
  const showHeaderSearch = useLocation().pathname !== '/workspace'

  return (
    <div className="flex min-h-screen flex-col">
      <header className="print:hidden sticky top-0 z-30 border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="flex h-14 items-center justify-between gap-2 px-3 sm:px-4">
          <div className="flex items-center gap-2">
            <button
              type="button"
              className="rounded-md p-2 text-slate-600 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 md:hidden dark:text-slate-300 dark:hover:bg-slate-800"
              aria-label={mobileOpen ? 'Close navigation' : 'Open navigation'}
              aria-expanded={mobileOpen}
              aria-controls="mobile-nav"
              onClick={() => setMobileOpen((o) => !o)}
            >
              <svg
                aria-hidden="true"
                viewBox="0 0 24 24"
                className="h-5 w-5"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
              >
                <path d={mobileOpen ? 'M6 6l12 12M18 6L6 18' : 'M4 6h16M4 12h16M4 18h16'} />
              </svg>
            </button>
            <Logo />
          </div>
          {showHeaderSearch && (
            <div className="hidden min-w-0 flex-1 justify-center px-2 sm:flex">
              <GlobalSearch />
            </div>
          )}
          <div className="flex items-center gap-1">
            <ThemeToggle />
            <UserMenu />
          </div>
        </div>
        {mobileOpen && (
          <nav
            id="mobile-nav"
            aria-label="Workspace"
            className="border-t border-slate-200 px-3 py-2 md:hidden dark:border-slate-800"
          >
            <SidebarNav onNavigate={() => setMobileOpen(false)} />
          </nav>
        )}
      </header>

      <div className="flex flex-1">
        <aside className="hidden w-56 shrink-0 print:!hidden border-r border-slate-200 bg-white p-3 md:block dark:border-slate-800 dark:bg-slate-900">
          <nav aria-label="Workspace">
            <SidebarNav />
          </nav>
        </aside>
        <main
          id="main"
          tabIndex={-1}
          className="min-w-0 flex-1 px-3 py-6 focus:outline-none sm:px-6"
        >
          <div className="mx-auto max-w-5xl">
            <Suspense fallback={<RouteFallback />}>
              <Outlet />
            </Suspense>
          </div>
          <OnboardingModal />
        </main>
      </div>
      <div className="print:hidden">
        <Footer />
      </div>
    </div>
  )
}

export function PageHeader({ title, description }: { title: string; description?: string }) {
  return (
    <div className="mb-6">
      <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
      {description && (
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{description}</p>
      )}
    </div>
  )
}
