// Loaded lazily: pulls in Plotly.
import Plotly from 'plotly.js-finance-dist-min'
import createPlotlyComponent from 'react-plotly.js/factory'

import type { FundamentalOutput } from '@/api/agents'
import { formatMetricValue } from '@/lib/metrics'
import { useThemeStore } from '@/store/theme'

const Plot = createPlotlyComponent(Plotly)
type Row = FundamentalOutput['history'][number]

const BARS = [
  { metric: 'total_revenue', name: 'Revenue', color: '#0072B2' },
  { metric: 'net_income', name: 'Net income', color: '#009E73' },
]
const LINES = [
  { metric: 'gross_margin', name: 'Gross margin', color: '#0072B2' },
  { metric: 'operating_margin', name: 'Operating margin', color: '#D55E00' },
  { metric: 'net_margin', name: 'Net margin', color: '#009E73' },
]

/** Stored values oldest first. A missing year stays a gap. */
function points(row: Row | undefined) {
  const values = [...(row?.values ?? [])].sort((a, b) => a.period_end.localeCompare(b.period_end))
  return { x: values.map((v) => `FY ${v.period_end.slice(0, 7)}`), y: values.map((v) => v.value) }
}

export default function FinancialCharts({ history }: { history: Row[] }) {
  const dark = useThemeStore((s) => s.theme) === 'dark'
  const grid = dark ? '#1e293b' : '#e2e8f0'
  const layout = {
    autosize: true,
    margin: { l: 56, r: 8, t: 8, b: 32 },
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
    font: { color: dark ? '#e2e8f0' : '#334155', size: 11 },
    legend: { orientation: 'h' as const, y: -0.2 },
    xaxis: { type: 'category' as const, gridcolor: grid },
  }
  const config = { displaylogo: false, responsive: true, displayModeBar: false } as const
  const find = (metric: string) => history.find((r) => r.metric === metric)
  const unit = find('total_revenue')?.unit ?? find('net_income')?.unit ?? ''
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <figure className="m-0" aria-label={`Revenue and net income by fiscal year, in ${unit}`}>
        <Plot
          data={BARS.map((b) => ({
            type: 'bar' as const,
            name: b.name,
            ...points(find(b.metric)),
            marker: { color: b.color },
            customdata: points(find(b.metric)).y.map((v) => formatMetricValue(v, unit)),
            hovertemplate: `%{x}<br>${b.name}: %{customdata}<extra></extra>`,
          }))}
          layout={{
            ...layout,
            barmode: 'group',
            yaxis: { title: { text: unit }, gridcolor: grid, exponentformat: 'B' },
          }}
          config={config}
          useResizeHandler
          style={{ width: '100%', height: 280 }}
        />
      </figure>
      <figure
        className="m-0"
        aria-label="Gross, operating and net margin by fiscal year, in percent"
      >
        <Plot
          data={LINES.map((l) => ({
            type: 'scatter' as const,
            mode: 'lines+markers' as const,
            name: l.name,
            ...points(find(l.metric)),
            connectgaps: false,
            line: { color: l.color, width: 2 },
            hovertemplate: `%{x}<br>${l.name}: %{y:.2f}%<extra></extra>`,
          }))}
          layout={{ ...layout, yaxis: { ticksuffix: '%', gridcolor: grid } }}
          config={config}
          useResizeHandler
          style={{ width: '100%', height: 280 }}
        />
      </figure>
    </div>
  )
}
