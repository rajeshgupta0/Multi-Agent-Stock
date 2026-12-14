import type { ChartData } from '@/api/agents'

/** Okabe–Ito colour-blind-safe palette. */
export const PALETTE = {
  close: '#0072B2',
  orange: '#E69F00',
  sky: '#56B4E9',
  green: '#009E73',
  yellow: '#F0E442',
  vermillion: '#D55E00',
  purple: '#CC79A7',
  grey: '#999999',
} as const

export const OVERLAY_COLORS: Record<string, string> = {
  sma_5: PALETTE.orange,
  sma_20: PALETTE.sky,
  sma_50: PALETTE.green,
  sma_200: PALETTE.purple,
  ema_12: PALETTE.vermillion,
  ema_20: PALETTE.orange,
  ema_26: PALETTE.grey,
  ema_50: PALETTE.green,
}

export type PanelId = 'rsi' | 'macd' | 'volatility'

export function hasData(values: (number | null)[] | undefined): boolean {
  return Boolean(values?.some((v) => v !== null))
}

/** Which lower panels have data; panels without any values are not drawn (never blank). */
export function availablePanels(chart: ChartData): PanelId[] {
  const out: PanelId[] = []
  if (hasData(chart.series.rsi)) out.push('rsi')
  if (hasData(chart.series.macd_line)) out.push('macd')
  if (Object.keys(chart.series).some((k) => k.startsWith('hv_') && hasData(chart.series[k]))) {
    out.push('volatility')
  }
  return out
}

/** Vertical domains: price gets ~half; each lower panel shares the rest. */
export function panelDomains(panels: PanelId[]): {
  price: [number, number]
  panels: Record<string, [number, number]>
} {
  if (panels.length === 0) return { price: [0, 1], panels: {} }
  const gap = 0.04
  const priceShare = 0.5
  const lowerTotal = 1 - priceShare - gap
  const each = (lowerTotal - gap * (panels.length - 1)) / panels.length
  const domains: Record<string, [number, number]> = {}
  let top = lowerTotal
  for (const p of panels) {
    domains[p] = [Math.max(0, top - each), top]
    top -= each + gap
  }
  return { price: [1 - priceShare, 1], panels: domains }
}
