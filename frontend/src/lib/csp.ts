/**
 * Content-Security-Policy for the single-page app. Used by the Vite dev/preview servers;
 * deploy/nginx/security-headers.conf carries the same policy for production (keep in sync:
 * `npm run test` checks it).
 *
 * - script-src 'self': no inline or eval'd script (the theme bootstrap is /theme-init.js).
 * - style-src 'unsafe-inline': Plotly writes <style> tags and style attributes at runtime,
 *   and the report preview (iframe srcdoc, which inherits this policy) uses inline CSS.
 * - img-src data: blob:: Plotly's "download plot" and report chart images are data/blob URLs.
 * - connect-src: the API origin (same origin behind nginx; :8000 in development).
 * - frame-src 'self' / frame-ancestors 'none': the app may frame its own report preview but
 *   cannot itself be framed (clickjacking).
 */
export function spaCsp(apiOrigin: string | null): string {
  const connect = ["'self'", apiOrigin].filter(Boolean).join(' ')
  return [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src ${connect}`,
    "frame-src 'self'",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join('; ')
}

export const SPA_SECURITY_HEADERS = (apiOrigin: string | null): Record<string, string> => ({
  'Content-Security-Policy': spaCsp(apiOrigin),
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'X-Frame-Options': 'DENY',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
})
