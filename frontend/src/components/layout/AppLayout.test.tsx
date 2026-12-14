import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach } from 'vitest'

import { DISCLAIMER } from '@/lib/constants'
import { useThemeStore } from '@/store/theme'
import { json, mockFetch, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

beforeEach(() => {
  resetStores()
  localStorage.clear()
})

describe('public shell', () => {
  it('renders logo, auth links and the disclaimer on the landing page', async () => {
    mockFetch()
    renderRoute('/')
    expect(screen.getByRole('link', { name: /stocksage/i })).toHaveAttribute('href', '/')
    expect(await screen.findByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/login')
    expect(screen.getByRole('link', { name: 'Create account' })).toBeInTheDocument()
    expect(screen.getByText(DISCLAIMER)).toBeInTheDocument()
    expect(await screen.findByText('API: ok (v0.1.0)')).toBeInTheDocument()
  })

  it('shows NotFound for unknown routes', () => {
    mockFetch()
    renderRoute('/no/such/page')
    expect(screen.getByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })
})

describe('workspace shell', () => {
  it('has the sidebar, user menu, welcome card and disclaimer', async () => {
    mockFetch({ 'POST /auth/refresh': json(tokens()) })
    renderRoute('/workspace')
    expect(await screen.findByText('Search a company to start your research.')).toBeInTheDocument()
    const [nav] = screen.getAllByRole('navigation', { name: 'Workspace' })
    if (!nav) throw new Error('workspace navigation not rendered')
    for (const label of [
      'Dashboard',
      'Watchlist',
      'Compare',
      'Research History',
      'Reports',
      'Glossary',
      'Settings',
    ]) {
      expect(nav).toHaveTextContent(label)
    }
    expect(screen.getByText(DISCLAIMER)).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /open user menu/i }))
    const menu = screen.getByRole('menu', { name: 'User menu' })
    expect(menu).toHaveTextContent('Profile')
    expect(menu).toHaveTextContent('Change password')
    expect(menu).toHaveTextContent('Log out')
    expect(screen.getByRole('menuitem', { name: 'Profile' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('logout goes back to /login', async () => {
    mockFetch({
      'POST /auth/refresh': json(tokens()),
      'POST /auth/logout': new Response(null, { status: 204 }),
    })
    const { router } = renderRoute('/workspace')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /open user menu/i }))
    await user.click(screen.getByRole('menuitem', { name: 'Log out' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/login'))
  })
})

describe('theme toggle', () => {
  it('toggles dark mode and saves the choice to localStorage', async () => {
    mockFetch()
    useThemeStore.getState().setTheme('light')
    renderRoute('/')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Switch to dark theme' }))
    expect(document.documentElement).toHaveClass('dark')
    expect(localStorage.getItem('stocksage-theme')).toBe('dark')
    await user.click(screen.getByRole('button', { name: 'Switch to light theme' }))
    expect(document.documentElement).not.toHaveClass('dark')
    expect(localStorage.getItem('stocksage-theme')).toBe('light')
  })
})
