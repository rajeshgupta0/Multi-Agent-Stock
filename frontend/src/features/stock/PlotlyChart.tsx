// Loaded lazily (React.lazy): Plotly is large and only needed on the stock page.
import Plotly from 'plotly.js-finance-dist-min'
import createPlotlyComponent from 'react-plotly.js/factory'

import type { PriceBar } from '@/api/market'
import { useThemeStore } from '@/store/theme'

const Plot = createPlotlyComponent(Plotly)
const CHART_HEIGHT = 360

export interface PlotlyChartProps {
  bars: PriceBar[]
  currency: string
  symbol: string
}

export default function PlotlyChart({ bars, currency, symbol }: PlotlyChartProps) {
  const dark = useThemeStore((s) => s.theme) === 'dark'
  const text = dark ? '#e2e8f0' : '#334155'
  const grid = dark ? '#1e293b' : '#e2e8f0'
  // Missing closes are left as gaps in the line (never connected or filled).
  const x = bars.map((b) => b.date)
  const ohlcv = bars.map((b) => [
    b.open ?? 'n/a',
    b.high ?? 'n/a',
    b.low ?? 'n/a',
    b.close ?? 'n/a',
    b.volume ?? 'n/a',
  ])
  return (
    <figure
      className="m-0"
      aria-label={`Closing price and volume chart for ${symbol}, prices in ${currency}`}
    >
      <Plot
        data={[
          {
            type: 'scatter',
            mode: 'lines',
            name: `Close (${currency})`,
            x,
            y: bars.map((b) => b.close),
            connectgaps: false,
            line: { color: '#0f766e', width: 2 },
            customdata: ohlcv,
            hovertemplate:
              '%{x|%d %b %Y}<br>' +
              `Open: %{customdata[0]:,.2f} ${currency}<br>` +
              `High: %{customdata[1]:,.2f} ${currency}<br>` +
              `Low: %{customdata[2]:,.2f} ${currency}<br>` +
              `Close: %{customdata[3]:,.2f} ${currency}<br>` +
              'Volume: %{customdata[4]:,}<extra></extra>',
          },
          {
            type: 'bar',
            name: 'Volume',
            x,
            y: bars.map((b) => b.volume),
            yaxis: 'y2',
            marker: { color: dark ? '#334155' : '#cbd5e1' },
            hoverinfo: 'skip',
          },
        ]}
        layout={{
          autosize: true,
          margin: { l: 56, r: 56, t: 8, b: 32 },
          paper_bgcolor: 'rgba(0,0,0,0)',
          plot_bgcolor: 'rgba(0,0,0,0)',
          font: { color: text, size: 11 },
          showlegend: false,
          hovermode: 'x unified',
          xaxis: { type: 'date', gridcolor: grid },
          yaxis: { title: { text: `Close (${currency})` }, gridcolor: grid, side: 'left' },
          yaxis2: {
            title: { text: 'Volume' },
            overlaying: 'y',
            side: 'right',
            showgrid: false,
            rangemode: 'tozero',
          },
        }}
        config={{
          displaylogo: false,
          responsive: true,
          modeBarButtonsToRemove: ['lasso2d', 'select2d'],
        }}
        useResizeHandler
        // With useResizeHandler Plotly fills its container, so the container needs a height.
        style={{ width: '100%', height: CHART_HEIGHT }}
      />
    </figure>
  )
}
