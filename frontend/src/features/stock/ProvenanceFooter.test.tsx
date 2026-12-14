import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ProvenanceFooter } from './common'

const provenance = {
  source: 'yfinance',
  source_url: null,
  retrieved_at: '2026-12-10T09:30:00Z',
}

describe('ProvenanceFooter', () => {
  it('labels data served from cache with its retrieval time', () => {
    render(<ProvenanceFooter provenance={provenance} servedFrom="stale_cache" isStale />)
    const note = screen.getByTestId('served-from-cache')
    expect(note).toHaveTextContent(/Served from cache, retrieved/)
    expect(note).toHaveTextContent(/2026/)
    expect(note).toHaveAttribute('role', 'status')
  })

  it('shows no cache note for fresh provider data', () => {
    render(<ProvenanceFooter provenance={provenance} servedFrom="provider" />)
    expect(screen.queryByTestId('served-from-cache')).toBeNull()
    expect(screen.getByTestId('provenance')).toHaveTextContent('Source: yfinance')
  })
})
