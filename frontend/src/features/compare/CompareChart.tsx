// Loaded lazily (React.lazy): Plotly is large.
import Plotly from 'plotly.js-finance-dist-min'
import createPlotlyComponent from 'react-plotly.js/factory'

import { useThemeStore } from '@/store/theme'

const Plot = createPlotlyComponent(Plotly)
// Colour-blind-safe categorical palette (Okabe–Ito), plus distinct dash styles per line.
const COLORS = ['#0072B2', '#D55E00', '#009E73', '#CC79A7']
const DASHES = ['solid', 'dash', 'dot', 'dashdot'] as const

export default function CompareChart({
  dates,
  series,
  currency,
}: {
  dates: string[]
  series: { key: string; values: number[] }[]
  currency: string
}) {
  const dark = useThemeStore((s) => s.theme) === 'dark'
  const text = dark ? '#e2e8f0' : '#334155'
  const grid = dark ? '#1e293b' : '#e2e8f0'
  return (
    <Plot
      data={series.map((s, i) => ({
        type: 'scatter' as const,
        mode: 'lines' as const,
        name: s.key,
        x: dates,
        y: s.values,
        line: { color: COLORS[i % 4], width: 2, dash: DASHES[i % 4] },
        hovertemplate: `${s.key}: %{y:.1f}<extra></extra>`,
      }))}
      layout={{
        autosize: true,
        margin: { l: 48, r: 16, t: 8, b: 32 },
        paper_bgcolor: 'rgba(0,0,0,0)',
        plot_bgcolor: 'rgba(0,0,0,0)',
        font: { color: text, size: 11 },
        hovermode: 'x unified',
        legend: { orientation: 'h', y: 1.1 },
        xaxis: { type: 'date', gridcolor: grid },
        yaxis: { title: { text: `Rebased (start = 100, ${currency})` }, gridcolor: grid },
        shapes: [
          {
            type: 'line',
            xref: 'paper',
            x0: 0,
            x1: 1,
            y0: 100,
            y1: 100,
            line: { color: grid, dash: 'dot' },
          },
        ],
      }}
      config={{
        displaylogo: false,
        responsive: true,
        modeBarButtonsToRemove: ['lasso2d', 'select2d'],
      }}
      useResizeHandler
      style={{ width: '100%', height: 360 }}
    />
  )
}
