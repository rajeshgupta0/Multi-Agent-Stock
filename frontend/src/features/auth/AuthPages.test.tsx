import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach } from 'vitest'

import { useAuthStore } from '@/store/auth'
import { apiError, json, mockFetch, TEST_USER, tokens } from '@/test/mockFetch'
import { renderRoute, resetStores } from '@/test/renderWithProviders'

beforeEach(() => resetStores())

describe('login page', () => {
  it('shows "Incorrect email or password" and focuses the error', async () => {
    mockFetch({
      'POST /auth/login': apiError(401, 'INVALID_CREDENTIALS', 'Incorrect email or password'),
    })
    renderRoute('/login')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'alice@example.com')
    await user.type(screen.getByLabelText('Password'), 'wrong-pass-1')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Incorrect email or password')
    expect(alert).toHaveFocus()
    expect(useAuthStore.getState().status).toBe('anonymous')
  })

  it('shows inline errors with aria-invalid for empty fields', async () => {
    mockFetch()
    renderRoute('/login')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Sign in' }))
    const email = screen.getByLabelText('Email')
    expect(email).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('Email is required')).toBeInTheDocument()
    expect(email).toHaveFocus()
  })

  it('signs in and lands on the workspace', async () => {
    mockFetch({ 'POST /auth/login': json(tokens()) })
    const { router } = renderRoute('/login')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'alice@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct-horse-42')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/workspace'))
    expect(await screen.findByText('Search a company to start your research.')).toBeInTheDocument()
  })

  it('show/hide toggles the password visibility', async () => {
    mockFetch()
    renderRoute('/login')
    const user = userEvent.setup()
    const input = await screen.findByLabelText('Password')
    expect(input).toHaveAttribute('type', 'password')
    await user.click(screen.getByRole('button', { name: 'Show password' }))
    expect(input).toHaveAttribute('type', 'text')
  })
})

describe('register page', () => {
  it('validates inline and shows the live strength hint', async () => {
    mockFetch()
    renderRoute('/register')
    const user = userEvent.setup()
    const password = await screen.findByLabelText('Password')
    await user.type(password, 'abc')
    expect(screen.getByText(/Strength:/)).toHaveTextContent('Too short')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(password).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('Password must be at least 8 characters')).toBeInTheDocument()
    expect(screen.getByLabelText('Email')).toHaveFocus() // first invalid field gets focus
  })

  it('reports mismatched confirmation', async () => {
    mockFetch()
    renderRoute('/register')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'alice@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct-horse-42')
    await user.type(screen.getByLabelText('Confirm password'), 'correct-horse-43')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByText('Passwords do not match')).toBeInTheDocument()
    expect(screen.getByLabelText('Confirm password')).toHaveAttribute('aria-invalid', 'true')
  })

  it('shows the server banner when the email is taken', async () => {
    mockFetch({
      'POST /auth/register': apiError(
        409,
        'EMAIL_TAKEN',
        'An account with this email already exists',
      ),
    })
    renderRoute('/register')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'alice@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct-horse-42')
    await user.type(screen.getByLabelText('Confirm password'), 'correct-horse-42')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'An account with this email already exists',
    )
  })

  it('registers, auto-logs-in and goes to the workspace', async () => {
    const { calls } = mockFetch({
      'POST /auth/register': json({ user: TEST_USER }, 201),
      'POST /auth/login': json(tokens()),
    })
    const { router } = renderRoute('/register')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'alice@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct-horse-42')
    await user.type(screen.getByLabelText('Confirm password'), 'correct-horse-42')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/workspace'))
    expect(calls.map((c) => c.path)).toContain('/auth/login')
  })
})

describe('route guards', () => {
  it('redirects anonymous users from the workspace to /login', async () => {
    mockFetch()
    const { router } = renderRoute('/watchlist')
    await waitFor(() => expect(router.state.location.pathname).toBe('/login'))
  })

  it('restores the session on load and redirects away from /login', async () => {
    mockFetch({ 'POST /auth/refresh': json(tokens()), 'GET /watchlist': json({ items: [] }) })
    const { router } = renderRoute('/login')
    await waitFor(() => expect(router.state.location.pathname).toBe('/workspace'))
  })
})
