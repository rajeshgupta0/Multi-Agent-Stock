import { formatDate } from '@/lib/format'
import { formatPrice } from '@/lib/money'

/** Tiny SVG line of stored closes. The description gives the same facts in words. */
export function Sparkline({
  dates,
  closes,
  currency,
  label,
  width = 120,
  height = 36,
}: {
  dates: string[]
  closes: number[]
  currency: string
  label: string
  width?: number
  height?: number
}) {
  if (closes.length < 2) return null
  const min = Math.min(...closes)
  const max = Math.max(...closes)
  const span = max - min || 1
  const step = width / (closes.length - 1)
  const points = closes
    .map(
      (c, i) =>
        `${(i * step).toFixed(1)},${(height - ((c - min) / span) * (height - 4) - 2).toFixed(1)}`,
    )
    .join(' ')
  const first = closes[0] ?? 0
  const last = closes[closes.length - 1] ?? 0
  const up = last >= first
  const desc = `${label}: ${closes.length} daily closes from ${formatDate(dates[0])} to ${formatDate(
    dates[dates.length - 1],
  )}, from ${formatPrice(first, currency)} to ${formatPrice(last, currency)}; low ${formatPrice(
    min,
    currency,
  )}, high ${formatPrice(max, currency)}.`
  return (
    <svg
      role="img"
      aria-label={desc}
      viewBox={`0 0 ${width} ${height}`}
      width={width}
      height={height}
      className={up ? 'text-emerald-700 dark:text-emerald-400' : 'text-red-700 dark:text-red-400'}
    >
      <title>{desc}</title>
      <polyline fill="none" stroke="currentColor" strokeWidth="1.5" points={points} />
    </svg>
  )
}
