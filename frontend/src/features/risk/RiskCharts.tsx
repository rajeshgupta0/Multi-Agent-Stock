// Loaded lazily: pulls in Plotly.
import Plotly from 'plotly.js-finance-dist-min'
import createPlotlyComponent from 'react-plotly.js/factory'

import type { DrawdownInfo, RiskOutput } from '@/api/agents'
import { useThemeStore } from '@/store/theme'

const Plot = createPlotlyComponent(Plotly)
const CONFIG = { displaylogo: false, responsive: true, displayModeBar: false } as const

function useColors() {
  const dark = useThemeStore((s) => s.theme) === 'dark'
  return { text: dark ? '#e2e8f0' : '#334155', grid: dark ? '#1e293b' : '#e2e8f0' }
}

export function UnderwaterChart({
  chart,
  drawdown,
}: {
  chart: NonNullable<RiskOutput['drawdown_chart']>
  drawdown: DrawdownInfo | null
}) {
  const { text, grid } = useColors()
  const pct = chart.drawdown.map((d) => d * 100)
  const markers: { x: string; y: number; label: string; color: string }[] = []
  if (drawdown?.peak_date)
    markers.push({ x: drawdown.peak_date, y: 0, label: 'Peak', color: '#059669' })
  if (drawdown?.trough_date && drawdown.max_drawdown !== null)
    markers.push({
      x: drawdown.trough_date,
      y: drawdown.max_drawdown * 100,
      label: 'Trough',
      color: '#dc2626',
    })
  if (drawdown?.recovery_date)
    markers.push({ x: drawdown.recovery_date, y: 0, label: 'Recovery', color: '#2563eb' })
  return (
    <figure
      className="m-0"
      aria-label="Underwater chart: percentage below the running peak close, with peak and trough of the maximum drawdown"
    >
      <Plot
        data={[
          {
            type: 'scatter',
            mode: 'lines',
            x: chart.dates,
            y: pct,
            fill: 'tozeroy',
            name: 'Drawdown',
            line: { color: '#dc2626', width: 1 },
            fillcolor: 'rgba(220,38,38,0.15)',
            hovertemplate: '%{x}: %{y:.2f}%<extra></extra>',
          },
          {
            type: 'scatter',
            mode: 'text+markers',
            x: markers.map((m) => m.x),
            y: markers.map((m) => m.y),
            text: markers.map((m) => m.label),
            textposition: 'bottom center',
            marker: { size: 9, color: markers.map((m) => m.color) },
            name: 'Max drawdown points',
            hovertemplate: '%{text}: %{x}<extra></extra>',
          },
        ]}
        layout={{
          autosize: true,
          margin: { l: 48, r: 12, t: 8, b: 32 },
          paper_bgcolor: 'rgba(0,0,0,0)',
          plot_bgcolor: 'rgba(0,0,0,0)',
          font: { color: text, size: 11 },
          showlegend: false,
          xaxis: { gridcolor: grid },
          yaxis: { gridcolor: grid, ticksuffix: '%', title: { text: 'Below peak' } },
        }}
        config={CONFIG}
        useResizeHandler
        style={{ width: '100%', height: 280 }}
      />
    </figure>
  )
}

export function ReturnHistogram({ hist }: { hist: NonNullable<RiskOutput['return_histogram']> }) {
  const { text, grid } = useColors()
  const centers = hist.counts.map(
    (_, i) => (((hist.bin_edges[i] ?? 0) + (hist.bin_edges[i + 1] ?? 0)) / 2) * 100,
  )
  const width =
    hist.bin_edges.length > 1 ? ((hist.bin_edges[1] ?? 0) - (hist.bin_edges[0] ?? 0)) * 100 : 1
  const maxCount = Math.max(1, ...hist.counts)
  const shapes =
    hist.var !== null
      ? [
          {
            type: 'line' as const,
            x0: -hist.var * 100,
            x1: -hist.var * 100,
            y0: 0,
            y1: maxCount,
            line: { color: '#dc2626', width: 2, dash: 'dash' as const },
          },
        ]
      : []
  const annotations =
    hist.var !== null
      ? [
          {
            x: -hist.var * 100,
            y: maxCount,
            text: `VaR 95%: −${(hist.var * 100).toFixed(2)}%`,
            showarrow: false,
            xanchor: 'right' as const,
            font: { color: '#dc2626' },
          },
        ]
      : []
  return (
    <figure
      className="m-0"
      aria-label={`Histogram of ${hist.n_returns} daily returns with the historical 95% VaR line`}
    >
      <Plot
        data={[
          {
            type: 'bar',
            x: centers,
            y: hist.counts,
            width,
            marker: { color: '#64748b' },
            hovertemplate: '%{x:.2f}%: %{y} days<extra></extra>',
            name: 'Days',
          },
        ]}
        layout={{
          autosize: true,
          margin: { l: 40, r: 12, t: 8, b: 36 },
          paper_bgcolor: 'rgba(0,0,0,0)',
          plot_bgcolor: 'rgba(0,0,0,0)',
          font: { color: text, size: 11 },
          bargap: 0.05,
          showlegend: false,
          shapes,
          annotations,
          xaxis: { gridcolor: grid, ticksuffix: '%', title: { text: 'Daily return' } },
          yaxis: { gridcolor: grid, title: { text: 'Days' } },
        }}
        config={CONFIG}
        useResizeHandler
        style={{ width: '100%', height: 280 }}
      />
    </figure>
  )
}

export default function RiskCharts({ output }: { output: RiskOutput }) {
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div>
        <h3 className="mb-1 text-sm font-medium">Drawdown (underwater)</h3>
        {output.drawdown_chart ? (
          <UnderwaterChart chart={output.drawdown_chart} drawdown={output.drawdown} />
        ) : (
          <p className="text-sm text-slate-600 dark:text-slate-400">Not available</p>
        )}
      </div>
      <div>
        <h3 className="mb-1 text-sm font-medium">Daily return distribution</h3>
        {output.return_histogram ? (
          <ReturnHistogram hist={output.return_histogram} />
        ) : (
          <p className="text-sm text-slate-600 dark:text-slate-400">Not available</p>
        )}
      </div>
    </div>
  )
}
