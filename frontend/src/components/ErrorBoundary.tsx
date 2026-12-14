import { Component, type ErrorInfo, type ReactNode } from 'react'

import { ServerErrorView } from '@/pages/ServerErrorPage'

interface State {
  error: Error | null
}

/**
 * Catches render errors anywhere below it and shows the 500 view instead of a blank page.
 * The error is logged to the console only (no user data is sent anywhere).
 */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, State> {
  override state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  override componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Unhandled UI error', error, info.componentStack)
  }

  override componentDidUpdate(prev: { resetKey?: string }) {
    // Navigating elsewhere clears the error.
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null })
  }

  override render() {
    if (this.state.error) {
      return <ServerErrorView onRetry={() => this.setState({ error: null })} />
    }
    return this.props.children
  }
}
