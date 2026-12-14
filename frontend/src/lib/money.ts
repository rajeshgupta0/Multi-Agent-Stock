/**
 * Display formatting for money and quantities. Formatting only: no calculations beyond
 * rescaling for display (all metrics are computed in Python on the backend).
 *
 * INR uses the Indian system: lakh (1,00,000) and crore (1,00,00,000), with en-IN grouping.
 * USD uses million / billion / trillion.
 */

export const NOT_AVAILABLE = 'Not available'

const SYMBOL: Record<string, string> = { INR: '₹', USD: '$' }

type Num = number | null | undefined

function isNum(v: Num): v is number {
  return typeof v === 'number' && Number.isFinite(v)
}

function grouped(value: number, locale: string, decimals: number): string {
  return new Intl.NumberFormat(locale, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value)
}

function withSign(negative: boolean, body: string): string {
  return negative ? `-${body}` : body
}

/** Compact money for large amounts (statements, market cap). */
export function formatMoney(value: Num, currency: string | null | undefined): string {
  if (!isNum(value)) return NOT_AVAILABLE
  const cur = (currency ?? '').toUpperCase()
  const abs = Math.abs(value)
  const neg = value < 0
  if (cur === 'INR') {
    const s = SYMBOL.INR
    if (abs >= 1e7) return withSign(neg, `${s}${grouped(abs / 1e7, 'en-IN', 2)} Cr`)
    if (abs >= 1e5) return withSign(neg, `${s}${grouped(abs / 1e5, 'en-IN', 2)} L`)
    return withSign(neg, `${s}${grouped(abs, 'en-IN', 2)}`)
  }
  if (cur === 'USD') {
    const s = SYMBOL.USD
    if (abs >= 1e12) return withSign(neg, `${s}${grouped(abs / 1e12, 'en-US', 2)}T`)
    if (abs >= 1e9) return withSign(neg, `${s}${grouped(abs / 1e9, 'en-US', 2)}B`)
    if (abs >= 1e6) return withSign(neg, `${s}${grouped(abs / 1e6, 'en-US', 2)}M`)
    return withSign(neg, `${s}${grouped(abs, 'en-US', 2)}`)
  }
  if (!cur) return grouped(value, 'en-US', 2)
  try {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: cur,
      notation: 'compact',
      maximumFractionDigits: 2,
    }).format(value)
  } catch {
    return `${grouped(value, 'en-US', 2)} ${cur}`
  }
}

/** Full-precision price (e.g. a share price), grouped per currency. */
export function formatPrice(value: Num, currency: string | null | undefined, decimals = 2): string {
  if (!isNum(value)) return NOT_AVAILABLE
  const cur = (currency ?? '').toUpperCase()
  const locale = cur === 'INR' ? 'en-IN' : 'en-US'
  const body = grouped(Math.abs(value), locale, decimals)
  const symbol = SYMBOL[cur]
  const text = symbol ? `${symbol}${body}` : cur ? `${body} ${cur}` : body
  return withSign(value < 0, text)
}

/** Counts (shares, volume): lakh/crore for Indian listings, K/M/B otherwise. */
export function formatQuantity(value: Num, currency: string | null | undefined): string {
  if (!isNum(value)) return NOT_AVAILABLE
  const abs = Math.abs(value)
  const neg = value < 0
  if ((currency ?? '').toUpperCase() === 'INR') {
    if (abs >= 1e7) return withSign(neg, `${grouped(abs / 1e7, 'en-IN', 2)} Cr`)
    if (abs >= 1e5) return withSign(neg, `${grouped(abs / 1e5, 'en-IN', 2)} L`)
    return withSign(neg, grouped(abs, 'en-IN', 0))
  }
  if (abs >= 1e9) return withSign(neg, `${grouped(abs / 1e9, 'en-US', 2)}B`)
  if (abs >= 1e6) return withSign(neg, `${grouped(abs / 1e6, 'en-US', 2)}M`)
  if (abs >= 1e4) return withSign(neg, `${grouped(abs / 1e3, 'en-US', 1)}K`)
  return withSign(neg, grouped(abs, 'en-US', 0))
}

export function formatPercent(value: Num, decimals = 2): string {
  if (!isNum(value)) return NOT_AVAILABLE
  const sign = value > 0 ? '+' : value < 0 ? '-' : ''
  return `${sign}${grouped(Math.abs(value), 'en-US', decimals)}%`
}

/** Signed change in price terms, e.g. "+₹12.50" / "-$0.31". */
export function formatChange(value: Num, currency: string | null | undefined): string {
  if (!isNum(value)) return NOT_AVAILABLE
  const formatted = formatPrice(Math.abs(value), currency)
  return value > 0 ? `+${formatted}` : value < 0 ? `-${formatted}` : formatted
}
