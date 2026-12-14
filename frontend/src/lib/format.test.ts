import { formatDate, formatDateTime } from './format'

describe('formatDateTime', () => {
  it('formats in local time and labels the time zone', () => {
    const out = formatDateTime('2026-12-01T10:00:00Z')
    expect(out).toMatch(/2026/)
    expect(out).toMatch(/(UTC|GMT|[A-Z]{2,5})/) // zone label present
  })

  it('says "Not available" for missing or invalid values', () => {
    expect(formatDateTime(null)).toBe('Not available')
    expect(formatDateTime('nonsense')).toBe('Not available')
    expect(formatDate(undefined)).toBe('Not available')
  })
})
