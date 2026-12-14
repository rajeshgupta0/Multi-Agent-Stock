// Loaded lazily: pulls in Plotly.
import Plotly from 'plotly.js-finance-dist-min'
import createPlotlyComponent from 'react-plotly.js/factory'

import type { SentimentAggregate, TimelinePoint } from '@/api/agents'
import { useThemeStore } from '@/store/theme'

const Plot = createPlotlyComponent(Plotly)

const SENTIMENT_COLORS = {
  positive: '#059669',
  negative: '#dc2626',
  neutral: '#64748b',
} as const

function useColors() {
  const dark = useThemeStore((s) => s.theme) === 'dark'
  return { text: dark ? '#e2e8f0' : '#334155', grid: dark ? '#1e293b' : '#e2e8f0' }
}

const CONFIG = { displaylogo: false, responsive: true, displayModeBar: false } as const

export function SentimentDonut({ aggregate }: { aggregate: SentimentAggregate }) {
  const { text } = useColors()
  const labels = ['positive', 'negative', 'neutral'] as const
  return (
    <figure className="m-0" aria-label="Sentiment counts: positive, negative and neutral articles">
      <Plot
        data={[
          {
            type: 'pie',
            hole: 0.55,
            labels: labels.map((l) => l[0]?.toUpperCase() + l.slice(1)),
            values: labels.map((l) => aggregate.counts[l]),
            marker: { colors: labels.map((l) => SENTIMENT_COLORS[l]) },
            textinfo: 'value',
            hovertemplate: '%{label}: %{value} articles (%{percent})<extra></extra>',
            sort: false,
          },
        ]}
        layout={{
          autosize: true,
          margin: { l: 8, r: 8, t: 8, b: 8 },
          paper_bgcolor: 'rgba(0,0,0,0)',
          font: { color: text, size: 11 },
          showlegend: true,
          legend: { orientation: 'h', y: -0.1 },
        }}
        config={CONFIG}
        useResizeHandler
        style={{ width: '100%', height: 240 }}
      />
    </figure>
  )
}

export function ScoreGauge({ score }: { score: number }) {
  const { text } = useColors()
  return (
    <figure
      className="m-0"
      aria-label={`Recency-weighted sentiment score ${score.toFixed(2)} on a scale from -1 to 1`}
    >
      <Plot
        data={[
          {
            type: 'indicator',
            mode: 'gauge+number',
            value: score,
            number: { valueformat: '.2f' },
            gauge: {
              axis: { range: [-1, 1], tickvals: [-1, -0.5, 0, 0.5, 1] },
              bar: { color: '#0f766e' },
              steps: [
                { range: [-1, -0.2], color: 'rgba(220,38,38,0.15)' },
                { range: [-0.2, 0.2], color: 'rgba(100,116,139,0.15)' },
                { range: [0.2, 1], color: 'rgba(5,150,105,0.15)' },
              ],
            },
          },
        ]}
        layout={{
          autosize: true,
          margin: { l: 24, r: 24, t: 16, b: 8 },
          paper_bgcolor: 'rgba(0,0,0,0)',
          font: { color: text, size: 11 },
        }}
        config={CONFIG}
        useResizeHandler
        style={{ width: '100%', height: 200 }}
      />
    </figure>
  )
}

export function TimelineChart({ points }: { points: TimelinePoint[] }) {
  const { text, grid } = useColors()
  const x = points.map((p) => p.date)
  const bar = (key: 'positive' | 'negative' | 'neutral') => ({
    type: 'bar' as const,
    name: key[0]?.toUpperCase() + key.slice(1),
    x,
    y: points.map((p) => p[key]),
    marker: { color: SENTIMENT_COLORS[key] },
    hovertemplate: `%{x|%d %b %Y}: %{y} ${key}<extra></extra>`,
  })
  return (
    <figure
      className="m-0"
      aria-label="Daily sentiment timeline: articles per day stacked by sentiment"
    >
      <Plot
        data={[bar('positive'), bar('neutral'), bar('negative')]}
        layout={{
          autosize: true,
          barmode: 'stack',
          margin: { l: 40, r: 8, t: 8, b: 32 },
          paper_bgcolor: 'rgba(0,0,0,0)',
          plot_bgcolor: 'rgba(0,0,0,0)',
          font: { color: text, size: 11 },
          xaxis: { type: 'date', gridcolor: grid },
          yaxis: { title: { text: 'Articles' }, gridcolor: grid, rangemode: 'tozero', dtick: 1 },
          legend: { orientation: 'h', y: -0.2 },
        }}
        config={CONFIG}
        useResizeHandler
        style={{ width: '100%', height: 260 }}
      />
    </figure>
  )
}

export default function NewsCharts({
  aggregate,
  timeline,
}: {
  aggregate: SentimentAggregate
  timeline: TimelinePoint[]
}) {
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <SentimentDonut aggregate={aggregate} />
      {aggregate.recency_weighted_score !== null ? (
        <ScoreGauge score={aggregate.recency_weighted_score} />
      ) : (
        <p className="self-center text-center text-sm text-slate-600 dark:text-slate-400">Score: Not available</p>
      )}
      <TimelineChart points={timeline} />
    </div>
  )
}
