import { lazy, Suspense } from 'react'

import type { PriceBar } from '@/api/market'
import { ChartDataTable } from '@/components/ChartDataTable'
import { formatDate } from '@/lib/format'
import { formatPrice, formatQuantity } from '@/lib/money'

import { Skeleton } from './common'

const PlotlyChart = lazy(() => import('./PlotlyChart'))

export function PriceChart({
  bars,
  currency,
  symbol,
}: {
  bars: PriceBar[]
  currency: string
  symbol: string
}) {
  if (bars.length === 0) {
    return (
      <p className="py-12 text-center text-sm text-slate-600 dark:text-slate-300">
        No price data is available for this period.
      </p>
    )
  }
  return (
    <div data-testid="price-chart">
      <Suspense
        fallback={
          <div role="status" aria-label="Loading chart">
            <Skeleton className="h-[360px] w-full" />
          </div>
        }
      >
        <PlotlyChart bars={bars} currency={currency} symbol={symbol} />
      </Suspense>
      <ChartDataTable
        caption={`${symbol} daily prices (${currency})`}
        rows={bars}
        rowKey={(b) => b.date}
        columns={[
          { key: 'd', header: 'Date', cell: (b) => formatDate(b.date) },
          { key: 'o', header: 'Open', numeric: true, cell: (b) => formatPrice(b.open, currency) },
          { key: 'h', header: 'High', numeric: true, cell: (b) => formatPrice(b.high, currency) },
          { key: 'l', header: 'Low', numeric: true, cell: (b) => formatPrice(b.low, currency) },
          { key: 'c', header: 'Close', numeric: true, cell: (b) => formatPrice(b.close, currency) },
          {
            key: 'v',
            header: 'Volume',
            numeric: true,
            cell: (b) => formatQuantity(b.volume, null),
          },
        ]}
      />
    </div>
  )
}
