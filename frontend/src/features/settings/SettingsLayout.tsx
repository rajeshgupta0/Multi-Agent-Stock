import { NavLink, Outlet } from 'react-router-dom'

import { PageHeader } from '@/components/layout/WorkspaceLayout'

const TABS = [
  { to: '/settings/profile', label: 'Profile' },
  { to: '/settings/preferences', label: 'Preferences' },
] as const

export function SettingsLayout() {
  return (
    <div>
      <PageHeader title="Settings" />
      <nav
        aria-label="Settings sections"
        className="mb-6 border-b border-slate-200 dark:border-slate-800"
      >
        <ul className="-mb-px flex gap-4">
          {TABS.map((t) => (
            <li key={t.to}>
              <NavLink
                to={t.to}
                className={({ isActive }) =>
                  `inline-block border-b-2 px-1 pb-2 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 ${
                    isActive
                      ? 'border-brand-700 text-brand-900 dark:border-brand-50 dark:text-brand-50'
                      : 'border-transparent text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
                  }`
                }
              >
                {t.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <Outlet />
    </div>
  )
}
