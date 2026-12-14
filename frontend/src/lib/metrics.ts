import { NOT_AVAILABLE } from './money'

export const METRIC_LABEL: Record<string, string> = {
  pe_ratio: 'P/E ratio',
  pb_ratio: 'P/B ratio',
  roe: 'Return on equity',
  net_margin: 'Net margin',
  debt_to_equity: 'Debt to equity',
  rsi_14: 'RSI (14)',
  volatility_annualised: 'Volatility (annualised)',
  max_drawdown_pct: 'Maximum drawdown',
  var_95_1d_pct: 'VaR 95%, 1 day',
  beta: 'Beta',
}

/** Format a stored metric value with its unit; never computes anything. */
export function formatMetricValue(value: number | null, unit: string | null, name = ''): string {
  if (value === null || !Number.isFinite(value)) return NOT_AVAILABLE
  const u = (unit ?? '').trim()
  if (name.startsWith('var_') || name.startsWith('cvar_')) return `−${value.toFixed(2)}%`
  if (u.startsWith('%')) return `${value.toFixed(2)}%`
  if (u === 'x' || u === 'ratio') return `${value.toFixed(2)}×`.replace('×', u === 'x' ? '×' : '')
  return value.toFixed(2)
}
