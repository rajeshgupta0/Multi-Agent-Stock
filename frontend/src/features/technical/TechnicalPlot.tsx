// Loaded lazily: pulls in Plotly.
import Plotly from 'plotly.js-finance-dist-min'
import { useRef } from 'react'
import createPlotlyComponent from 'react-plotly.js/factory'

import type { ChartData } from '@/api/agents'
import { Button } from '@/components/ui/Button'
import { useThemeStore } from '@/store/theme'

import { availablePanels, OVERLAY_COLORS, PALETTE, panelDomains } from './chartPanels'

const Plot = createPlotlyComponent(Plotly)
const HEIGHT = 820

type Trace = Record<string, unknown>

export interface TechnicalPlotProps {
  chart: ChartData
  overlays: string[]
  currency: string
  symbol: string
}

export default function TechnicalPlot({ chart, overlays, currency, symbol }: TechnicalPlotProps) {
  const dark = useThemeStore((s) => s.theme) === 'dark'
  const graphDiv = useRef<HTMLElement | null>(null)
  const text = dark ? '#e2e8f0' : '#334155'
  const grid = dark ? '#1e293b' : '#e2e8f0'
  const x = chart.dates
  const s = chart.series
  const panels = availablePanels(chart)
  const { price, panels: domains } = panelDomains(panels)
  const axisFor: Record<string, string> = {}
  panels.forEach((p, i) => {
    axisFor[p] = `y${i + 3}` // y = price, y2 = volume overlay, y3.. = lower panels
  })

  const traces: Trace[] = [
    {
      type: 'bar',
      name: 'Volume',
      x,
      y: s.volume,
      yaxis: 'y2',
      marker: { color: dark ? '#334155' : '#dbe3ec' },
      hovertemplate: 'Volume %{y:,}<extra></extra>',
    },
    {
      type: 'scatter',
      mode: 'lines',
      name: `Close (${currency})`,
      x,
      y: s.close,
      line: { color: PALETTE.close, width: 2 },
      hovertemplate: `Close %{y:,.2f} ${currency}<extra></extra>`,
    },
  ]
  for (const key of overlays) {
    if (!s[key]) continue
    const ema = key.startsWith('ema_')
    traces.push({
      type: 'scatter',
      mode: 'lines',
      name: key.replace('_', ' ').toUpperCase(),
      x,
      y: s[key],
      line: {
        color: OVERLAY_COLORS[key] ?? PALETTE.grey,
        width: 1.5,
        dash: ema ? 'dash' : 'solid',
      },
      hovertemplate: `${key.replace('_', ' ').toUpperCase()} %{y:,.2f}<extra></extra>`,
    })
  }

  const priceMarkers = chart.markers.filter((m) => m.panel === 'price')
  const closeAt = (d: string) => s.close?.[x.indexOf(d)] ?? null
  if (priceMarkers.length) {
    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: 'Golden / death cross',
      x: priceMarkers.map((m) => m.date),
      y: priceMarkers.map((m) => closeAt(m.date)),
      text: priceMarkers.map((m) => m.label),
      marker: {
        size: 12,
        symbol: priceMarkers.map((m) => (m.kind === 'golden_cross' ? 'star' : 'x')),
        color: priceMarkers.map((m) =>
          m.kind === 'golden_cross' ? PALETTE.green : PALETTE.vermillion,
        ),
        line: { width: 1, color: text },
      },
      hovertemplate: '%{text}<extra></extra>',
    })
  }
  const macdMarkers = chart.markers.filter((m) => m.panel === 'macd')
  if (macdMarkers.length) {
    // Also mark MACD crossovers on the price panel, at that day's close.
    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: 'MACD crossover',
      x: macdMarkers.map((m) => m.date),
      y: macdMarkers.map((m) => closeAt(m.date)),
      text: macdMarkers.map((m) => m.label),
      marker: {
        size: 9,
        symbol: macdMarkers.map((m) =>
          m.kind === 'macd_bullish' ? 'triangle-up' : 'triangle-down',
        ),
        color: macdMarkers.map((m) =>
          m.kind === 'macd_bullish' ? PALETTE.green : PALETTE.vermillion,
        ),
      },
      hovertemplate: '%{text}<extra></extra>',
    })
  }

  const shapes: Trace[] = []
  if (axisFor.rsi) {
    const ya = axisFor.rsi
    const ob = chart.rsi_bands.overbought ?? 70
    const os = chart.rsi_bands.oversold ?? 30
    traces.push({
      type: 'scatter',
      mode: 'lines',
      name: 'RSI',
      x,
      y: s.rsi,
      yaxis: ya,
      line: { color: PALETTE.purple, width: 1.5 },
      hovertemplate: 'RSI %{y:.1f}<extra></extra>',
    })
    shapes.push(
      {
        type: 'rect',
        xref: 'paper',
        x0: 0,
        x1: 1,
        yref: ya,
        y0: ob,
        y1: 100,
        fillcolor: PALETTE.vermillion,
        opacity: 0.08,
        line: { width: 0 },
      },
      {
        type: 'rect',
        xref: 'paper',
        x0: 0,
        x1: 1,
        yref: ya,
        y0: 0,
        y1: os,
        fillcolor: PALETTE.green,
        opacity: 0.08,
        line: { width: 0 },
      },
      {
        type: 'line',
        xref: 'paper',
        x0: 0,
        x1: 1,
        yref: ya,
        y0: ob,
        y1: ob,
        line: { color: PALETTE.vermillion, width: 1, dash: 'dot' },
      },
      {
        type: 'line',
        xref: 'paper',
        x0: 0,
        x1: 1,
        yref: ya,
        y0: os,
        y1: os,
        line: { color: PALETTE.green, width: 1, dash: 'dot' },
      },
    )
  }
  if (axisFor.macd) {
    const ya = axisFor.macd
    const hist = s.macd_histogram ?? []
    traces.push(
      {
        type: 'bar',
        name: 'Histogram',
        x,
        y: hist,
        yaxis: ya,
        marker: { color: hist.map((v) => ((v ?? 0) >= 0 ? PALETTE.green : PALETTE.vermillion)) },
        hovertemplate: 'Histogram %{y:.3f}<extra></extra>',
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: 'MACD',
        x,
        y: s.macd_line,
        yaxis: ya,
        line: { color: PALETTE.close, width: 1.5 },
        hovertemplate: 'MACD %{y:.3f}<extra></extra>',
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Signal',
        x,
        y: s.macd_signal,
        yaxis: ya,
        line: { color: PALETTE.orange, width: 1.5, dash: 'dash' },
        hovertemplate: 'Signal %{y:.3f}<extra></extra>',
      },
    )
    if (macdMarkers.length) {
      traces.push({
        type: 'scatter',
        mode: 'markers',
        name: 'Crossover',
        x: macdMarkers.map((m) => m.date),
        y: macdMarkers.map((m) => m.value),
        yaxis: ya,
        text: macdMarkers.map((m) => m.label),
        marker: {
          size: 9,
          symbol: macdMarkers.map((m) =>
            m.kind === 'macd_bullish' ? 'triangle-up' : 'triangle-down',
          ),
          color: macdMarkers.map((m) =>
            m.kind === 'macd_bullish' ? PALETTE.green : PALETTE.vermillion,
          ),
        },
        hovertemplate: '%{text}<extra></extra>',
      })
    }
  }
  if (axisFor.volatility) {
    const ya = axisFor.volatility
    const hvKeys = Object.keys(s)
      .filter((k) => k.startsWith('hv_'))
      .sort((a, b) => Number(a.slice(3)) - Number(b.slice(3)))
    hvKeys.forEach((k, i) => {
      traces.push({
        type: 'scatter',
        mode: 'lines',
        name: `HV ${k.slice(3)}d`,
        x,
        y: s[k],
        yaxis: ya,
        line: { color: i === 0 ? PALETTE.vermillion : PALETTE.sky, width: 1.5 },
        hovertemplate: `HV ${k.slice(3)}d %{y:.1f}%<extra></extra>`,
      })
    })
  }

  const layout: Record<string, unknown> = {
    autosize: true,
    margin: { l: 60, r: 60, t: 10, b: 10 },
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
    font: { color: text, size: 11 },
    hovermode: 'x unified',
    legend: { orientation: 'h', y: 1.04, x: 0 },
    shapes,
    // One shared x axis: zooming or using the range slider moves every panel together.
    xaxis: {
      type: 'date',
      gridcolor: grid,
      anchor: panels.length ? axisFor[panels[panels.length - 1] as string] : 'y',
      rangeslider: { visible: true, thickness: 0.05 },
    },
    yaxis: { domain: price, title: { text: `Price (${currency})` }, gridcolor: grid },
    yaxis2: {
      overlaying: 'y',
      side: 'right',
      showgrid: false,
      title: { text: 'Volume' },
      rangemode: 'tozero',
    },
  }
  panels.forEach((p, i) => {
    const titles: Record<string, string> = { rsi: 'RSI', macd: 'MACD', volatility: 'HV (% ann.)' }
    layout[`yaxis${i + 3}`] = {
      domain: domains[p],
      title: { text: titles[p] },
      gridcolor: grid,
      ...(p === 'rsi' ? { range: [0, 100] } : {}),
    }
  })

  const downloadPng = () => {
    if (graphDiv.current) {
      void Plotly.downloadImage(graphDiv.current, {
        format: 'png',
        filename: `${symbol}-technical`,
        width: 1400,
        height: 1000,
      })
    }
  }

  return (
    <div>
      <div className="mb-2 flex justify-end">
        <Button variant="secondary" className="px-2 py-1 text-xs" onClick={downloadPng}>
          Download chart PNG
        </Button>
      </div>
      <figure className="m-0" aria-label={`Technical indicator charts for ${symbol}`}>
        <Plot
          data={traces as Plotly.Data[]}
          layout={layout as Partial<Plotly.Layout>}
          config={{ displaylogo: false, responsive: true }}
          useResizeHandler
          style={{ width: '100%', height: HEIGHT }}
          onInitialized={(_fig, div) => {
            graphDiv.current = div
          }}
          onUpdate={(_fig, div) => {
            graphDiv.current = div
          }}
        />
      </figure>
    </div>
  )
}
