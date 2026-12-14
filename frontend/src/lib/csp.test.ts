import { describe, expect, it } from 'vitest'
import conf from '../../../deploy/nginx/security-headers.conf?raw'
import { SPA_SECURITY_HEADERS, spaCsp } from './csp'

describe('SPA content security policy', () => {
  it('allows no inline or eval script and forbids framing', () => {
    const csp = spaCsp(null)
    const script = csp.split('; ').find((d) => d.startsWith('script-src'))
    expect(script).toBe("script-src 'self'")
    expect(csp).not.toContain('unsafe-eval')
    expect(csp).toContain("frame-ancestors 'none'")
    expect(csp).toContain("object-src 'none'")
    expect(spaCsp('http://localhost:8000')).toContain("connect-src 'self' http://localhost:8000")
  })

  it('matches the production nginx headers', () => {
    for (const [name, value] of Object.entries(SPA_SECURITY_HEADERS(null))) {
      expect(conf).toContain(`add_header ${name} "${value}" always;`)
    }
  })
})
