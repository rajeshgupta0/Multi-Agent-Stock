import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, type RenderResult } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'

import { resetRestoreForTests } from '@/api/auth'
import { routes } from '@/routes'
import { useAuthStore } from '@/store/auth'
import { useToastStore } from '@/store/toast'

export function resetStores(): void {
  useAuthStore.setState({ accessToken: null, user: null, status: 'idle' })
  useToastStore.setState({ toasts: [] })
  resetRestoreForTests()
}

export function renderRoute(
  path: string,
): RenderResult & { router: ReturnType<typeof createMemoryRouter> } {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const result = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return Object.assign(result, { router })
}
