import { lazy } from 'react'
import { Navigate, type RouteObject } from 'react-router-dom'

import { AppLayout } from '@/components/layout/AppLayout'
import { RootShell } from '@/components/layout/RootShell'
import { WorkspaceLayout } from '@/components/layout/WorkspaceLayout'
import { GuestOnly, RequireAuth } from '@/features/auth/guards'
import { LandingPage } from '@/pages/LandingPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { RouteErrorPage, ServerErrorView } from '@/pages/ServerErrorPage'

// Route-level code splitting: each page is its own chunk, loaded on first visit
// (layouts wrap the outlet in <Suspense>).
const named = <K extends string>(load: () => Promise<Record<K, React.ComponentType>>, name: K) =>
  lazy(async () => ({ default: (await load())[name] }))

const LoginPage = named(() => import('@/features/auth/LoginPage'), 'LoginPage')
const RegisterPage = named(() => import('@/features/auth/RegisterPage'), 'RegisterPage')
const WorkspaceHome = named(() => import('@/features/search/WorkspaceHome'), 'WorkspaceHome')
const StockPage = named(() => import('@/features/stock/StockPage'), 'StockPage')
const WatchlistPage = named(() => import('@/features/watchlist/WatchlistPage'), 'WatchlistPage')
const ComparePage = named(() => import('@/features/compare/ComparePage'), 'ComparePage')
const ResearchHistoryPage = named(
  () => import('@/features/research/ResearchHistoryPage'),
  'ResearchHistoryPage',
)
const ResearchTaskPage = named(
  () => import('@/features/research/ResearchTaskPage'),
  'ResearchTaskPage',
)
const ReportsPage = named(() => import('@/pages/ReportsPage'), 'ReportsPage')
const ReportPage = named(() => import('@/features/reports/ReportPage'), 'ReportPage')
const AdminMetricsPage = named(() => import('@/pages/AdminMetricsPage'), 'AdminMetricsPage')
const GlossaryPage = named(() => import('@/features/learn/GlossaryPage'), 'GlossaryPage')
const AboutPage = named(() => import('@/features/learn/AboutPage'), 'AboutPage')
const SettingsLayout = named(() => import('@/features/settings/SettingsLayout'), 'SettingsLayout')
const ProfileSettingsPage = named(
  () => import('@/features/settings/ProfileSettingsPage'),
  'ProfileSettingsPage',
)
const PreferencesPage = named(
  () => import('@/features/settings/PreferencesPage'),
  'PreferencesPage',
)

export const routes: RouteObject[] = [
  {
    element: <RootShell />,
    errorElement: <RouteErrorPage />,
    children: [
      {
        element: <AppLayout />,
        children: [
          { index: true, element: <LandingPage /> },
          {
            element: <GuestOnly />,
            children: [
              { path: 'login', element: <LoginPage /> },
              { path: 'register', element: <RegisterPage /> },
            ],
          },
          { path: 'glossary', element: <GlossaryPage /> },
          { path: 'about', element: <AboutPage /> },
          { path: '500', element: <ServerErrorView onRetry={() => window.location.reload()} /> },
          { path: '*', element: <NotFoundPage /> },
        ],
      },
      {
        element: (
          <RequireAuth>
            <WorkspaceLayout />
          </RequireAuth>
        ),
        children: [
          { path: 'workspace', element: <WorkspaceHome /> },
          { path: 'stock/:exchange/:symbol', element: <StockPage /> },
          { path: 'watchlist', element: <WatchlistPage /> },
          { path: 'compare', element: <ComparePage /> },
          { path: 'research', element: <ResearchHistoryPage /> },
          { path: 'research/:taskId', element: <ResearchTaskPage /> },
          { path: 'admin/metrics', element: <AdminMetricsPage /> },
          { path: 'reports', element: <ReportsPage /> },
          { path: 'reports/:reportId', element: <ReportPage /> },
          {
            path: 'settings',
            element: <SettingsLayout />,
            children: [
              { index: true, element: <Navigate to="profile" replace /> },
              { path: 'profile', element: <ProfileSettingsPage /> },
              { path: 'preferences', element: <PreferencesPage /> },
            ],
          },
        ],
      },
    ],
  },
]
