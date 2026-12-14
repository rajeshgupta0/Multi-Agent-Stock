import type { MethodologyEntry, MetricValue, TechnicalOutput } from '@/api/agents'
import { formatPrice } from '@/lib/money'

export interface CardSpec {
  key: string
  title: string
  metric: MetricValue | undefined
  value: string
  status: string
  date: string | null
  formula: string
  period: string
}

function fmt(v: number, digits = 2): string {
  return v.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

function rsiStatus(v: number, overbought: number, oversold: number): string {
  if (v > overbought) return `Overbought zone (>${overbought})`
  if (v < oversold) return `Oversold zone (<${oversold})`
  return `Between ${oversold} and ${overbought}`
}

/** Builds the summary cards from the API output (formatting only; values come from the API). */
export function buildCards(out: TechnicalOutput): CardSpec[] {
  const metric = (name: string) => out.metrics.find((m) => m.name === name)
  const asOf = (out.inputs_summary.last_date as string | undefined) ?? null
  const currency = out.security.currency
  const close = metric('close')?.value ?? null
  const method = (indicator: string): MethodologyEntry | undefined =>
    out.methodology.find((m) => m.indicator === indicator)
  const cfg = out.config
  const overbought = cfg?.overbought ?? 70
  const oversold = cfg?.oversold ?? 30
  const cards: CardSpec[] = []

  const ma = (name: string, label: string, indicator: string) => {
    const m = metric(name)
    if (!m) return
    const v = m.value
    cards.push({
      key: name,
      title: label,
      metric: m,
      value: v !== null ? formatPrice(v, currency) : '',
      status:
        v !== null && close !== null
          ? close > v
            ? 'Close above'
            : close < v
              ? 'Close below'
              : 'Close equal'
          : '',
      date: asOf,
      formula: m.formula,
      period: m.period ?? method(indicator)?.period ?? '',
    })
  }
  for (const p of cfg?.sma_periods ?? [20, 50, 200]) ma(`sma_${p}`, `SMA ${p}`, 'SMA')
  for (const p of cfg?.ema_periods ?? [12, 26]) ma(`ema_${p}`, `EMA ${p}`, 'EMA')

  const rsiName = `rsi_${cfg?.rsi_period ?? 14}`
  const rsi = metric(rsiName)
  if (rsi) {
    cards.push({
      key: rsiName,
      title: `RSI ${cfg?.rsi_period ?? 14}`,
      metric: rsi,
      value: rsi.value !== null ? fmt(rsi.value, 1) : '',
      status: rsi.value !== null ? rsiStatus(rsi.value, overbought, oversold) : '',
      date: asOf,
      formula: method('RSI')?.formula ?? rsi.formula,
      period: rsi.period ?? '',
    })
  }

  const line = metric('macd_line')
  const signal = metric('macd_signal')
  if (line) {
    const both = line.value !== null && signal?.value != null
    cards.push({
      key: 'macd',
      title: 'MACD',
      metric: signal && signal.status !== 'ok' ? signal : line,
      value: line.value !== null ? fmt(line.value, 3) : '',
      status: both
        ? `${(line.value ?? 0) > (signal?.value ?? 0) ? 'Above' : 'Below'} signal (${fmt(signal?.value ?? 0, 3)})`
        : '',
      date: asOf,
      formula: method('MACD')?.formula ?? line.formula,
      period: line.period ?? '',
    })
  }

  const hv = metric('hv_20')
  if (hv) {
    const median = metric('hv_20_median_1y')
    const regime = median?.inputs.regime as string | undefined
    cards.push({
      key: 'hv_20',
      title: 'Volatility (20d)',
      metric: hv,
      value: hv.value !== null ? `${fmt(hv.value, 1)}%` : '',
      status:
        hv.value !== null && median?.value != null && regime
          ? `${regime === 'similar' ? 'Similar to' : regime === 'higher' ? 'Higher than' : 'Lower than'} 1-year median (${fmt(median.value, 1)}%)`
          : 'Annualised',
      date: asOf,
      formula: method('Historical volatility')?.formula ?? hv.formula,
      period: hv.period ?? '',
    })
  }

  const slope = metric('trend_slope')
  if (slope) {
    cards.push({
      key: 'trend',
      title: 'Trend',
      metric: slope,
      value: out.trend ? out.trend.charAt(0).toUpperCase() + out.trend.slice(1) : '',
      status: slope.value !== null ? `Slope ${fmt(slope.value, 3)} per session` : '',
      date: asOf,
      formula: method('Trend')?.formula ?? slope.formula,
      period: slope.period ?? '',
    })
  }
  return cards
}
