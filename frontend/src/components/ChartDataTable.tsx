import { VirtualTable, type Column } from '@/components/ui/Table'

/**
 * Text alternative for a chart: a collapsible, virtualised table of the same values the chart
 * draws, for screen-reader and keyboard users (and anyone who wants the exact numbers).
 */
export function ChartDataTable<T>({
  caption,
  rows,
  columns,
  rowKey,
}: {
  caption: string
  rows: T[]
  columns: Column<T>[]
  rowKey: (row: T, index: number) => string
}) {
  if (rows.length === 0) return null
  return (
    <details className="mt-3" data-testid="chart-data-table">
      <summary className="cursor-pointer text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600">
        Show chart data as a table ({rows.length} rows)
      </summary>
      <div className="mt-2">
        <VirtualTable caption={caption} rows={rows} columns={columns} rowKey={rowKey} />
      </div>
    </details>
  )
}
