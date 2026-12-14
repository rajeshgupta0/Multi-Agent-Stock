import { useState, type ReactNode } from 'react'

export interface Column<T> {
  key: string
  header: ReactNode
  cell: (row: T) => ReactNode
  numeric?: boolean
}

const cellBase = 'border-b border-slate-200 px-3 py-2 dark:border-slate-800'

/** Plain accessible table with a caption; right-aligned tabular numbers. */
export function Table<T>({
  caption,
  columns,
  rows,
  rowKey,
  captionHidden = false,
}: {
  caption: string
  columns: Column<T>[]
  rows: T[]
  rowKey: (row: T, index: number) => string
  captionHidden?: boolean
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <caption className={captionHidden ? 'sr-only' : 'mb-2 text-left text-sm font-medium'}>
          {caption}
        </caption>
        <thead>
          <tr>
            {columns.map((c) => (
              <th
                key={c.key}
                scope="col"
                className={`${cellBase} bg-slate-50 font-medium dark:bg-slate-800/60 ${c.numeric ? 'text-right' : 'text-left'}`}
              >
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={rowKey(row, i)}>
              {columns.map((c) => (
                <td
                  key={c.key}
                  className={`${cellBase} ${c.numeric ? 'text-right tabular-nums' : ''}`}
                >
                  {c.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const ROW_HEIGHT = 36

/**
 * Virtualised table for long lists (e.g. a chart's data-table alternative): only the rows in
 * view (plus overscan) are rendered. Fixed row height; the scroll box is keyboard focusable.
 */
export function VirtualTable<T>({
  caption,
  columns,
  rows,
  rowKey,
  height = 320,
  overscan = 8,
}: {
  caption: string
  columns: Column<T>[]
  rows: T[]
  rowKey: (row: T, index: number) => string
  height?: number
  overscan?: number
}) {
  const [scrollTop, setScrollTop] = useState(0)
  const start = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - overscan)
  const end = Math.min(rows.length, Math.ceil((scrollTop + height) / ROW_HEIGHT) + overscan)
  const visible = rows.slice(start, end)
  const padTop = start * ROW_HEIGHT
  const padBottom = (rows.length - end) * ROW_HEIGHT

  return (
    <div
      className="overflow-auto rounded-md border border-slate-200 dark:border-slate-800"
      style={{ maxHeight: height }}
      tabIndex={0}
      role="region"
      aria-label={`${caption} (scrollable, ${rows.length} rows)`}
      onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
    >
      <table className="w-full border-collapse text-sm" aria-rowcount={rows.length + 1}>
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 z-10">
          <tr aria-rowindex={1}>
            {columns.map((c) => (
              <th
                key={c.key}
                scope="col"
                className={`${cellBase} bg-slate-50 font-medium dark:bg-slate-800 ${c.numeric ? 'text-right' : 'text-left'}`}
              >
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {padTop > 0 && (
            <tr aria-hidden="true" style={{ height: padTop }}>
              <td colSpan={columns.length} />
            </tr>
          )}
          {visible.map((row, i) => (
            <tr
              key={rowKey(row, start + i)}
              aria-rowindex={start + i + 2}
              style={{ height: ROW_HEIGHT }}
            >
              {columns.map((c) => (
                <td
                  key={c.key}
                  className={`${cellBase} py-1 ${c.numeric ? 'text-right tabular-nums' : ''}`}
                >
                  {c.cell(row)}
                </td>
              ))}
            </tr>
          ))}
          {padBottom > 0 && (
            <tr aria-hidden="true" style={{ height: padBottom }}>
              <td colSpan={columns.length} />
            </tr>
          )}
        </tbody>
      </table>
    </div>
  )
}
