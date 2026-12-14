import { useMemo, useState } from 'react'

import type { PriceBar } from '@/api/market'
import { Button } from '@/components/ui/Button'
import { formatDate } from '@/lib/format'
import { formatPrice, formatQuantity } from '@/lib/money'

import { explainFlag } from './flags'

type SortKey = 'date' | 'open' | 'high' | 'low' | 'close' | 'volume'
const COLUMNS: { key: SortKey; label: string }[] = [
  { key: 'date', label: 'Date' },
  { key: 'open', label: 'Open' },
  { key: 'high', label: 'High' },
  { key: 'low', label: 'Low' },
  { key: 'close', label: 'Close' },
  { key: 'volume', label: 'Volume' },
]
export const OHLCV_PAGE_SIZE = 20

function compare(a: PriceBar, b: PriceBar, key: SortKey): number {
  if (key === 'date') return a.date.localeCompare(b.date)
  const x = a[key]
  const y = b[key]
  if (x === null && y === null) return 0
  if (x === null) return 1 // missing values sort last
  if (y === null) return -1
  return x - y
}

export function OhlcvTable({ bars, currency }: { bars: PriceBar[]; currency: string }) {
  const [sortKey, setSortKey] = useState<SortKey>('date')
  const [desc, setDesc] = useState(true)
  const [page, setPage] = useState(0)

  const sorted = useMemo(() => {
    const copy = [...bars].sort((a, b) => compare(a, b, sortKey))
    return desc ? copy.reverse() : copy
  }, [bars, sortKey, desc])
  const pages = Math.max(1, Math.ceil(sorted.length / OHLCV_PAGE_SIZE))
  const current = Math.min(page, pages - 1)
  const rows = sorted.slice(current * OHLCV_PAGE_SIZE, (current + 1) * OHLCV_PAGE_SIZE)

  const onSort = (key: SortKey) => {
    if (key === sortKey) setDesc((d) => !d)
    else {
      setSortKey(key)
      setDesc(key === 'date')
    }
    setPage(0)
  }

  const cell = (v: number | null) =>
    v === null ? (
      <span className="italic text-slate-600 dark:text-slate-400">Not available</span>
    ) : (
      formatPrice(v, currency)
    )

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="min-w-full text-sm">
          <caption className="sr-only">
            Daily prices in {currency}, sortable. Rows with data issues are highlighted.
          </caption>
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-600 dark:bg-slate-800/60 dark:text-slate-400">
            <tr>
              {COLUMNS.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  aria-sort={sortKey === c.key ? (desc ? 'descending' : 'ascending') : 'none'}
                  className={`px-3 py-2 ${c.key === 'date' ? 'text-left' : 'text-right'}`}
                >
                  <button
                    type="button"
                    onClick={() => onSort(c.key)}
                    className="inline-flex items-center gap-1 uppercase hover:text-slate-800 dark:hover:text-slate-200"
                  >
                    {c.label}
                    <span aria-hidden="true">{sortKey === c.key ? (desc ? '▼' : '▲') : ''}</span>
                  </button>
                </th>
              ))}
              <th scope="col" className="px-3 py-2 text-left">
                Flags
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {rows.map((b) => {
              const flagged = b.flags.length > 0
              return (
                <tr
                  key={b.date}
                  data-flagged={flagged || undefined}
                  className={flagged ? 'bg-amber-50 dark:bg-amber-950/30' : undefined}
                >
                  <th scope="row" className="whitespace-nowrap px-3 py-1.5 text-left font-normal">
                    {formatDate(b.date)}
                  </th>
                  <td className="px-3 py-1.5 text-right tabular-nums">{cell(b.open)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{cell(b.high)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{cell(b.low)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{cell(b.close)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {b.volume === null ? (
                      <span className="italic text-slate-600 dark:text-slate-400">Not available</span>
                    ) : (
                      formatQuantity(b.volume, currency)
                    )}
                  </td>
                  <td className="px-3 py-1.5">
                    {b.flags.map((f) => (
                      <span
                        key={f}
                        title={explainFlag(f)}
                        className="mr-1 inline-block cursor-help rounded bg-amber-200 px-1.5 py-0.5 text-[11px] font-medium text-amber-900 dark:bg-amber-900 dark:text-amber-100"
                      >
                        {f.replaceAll('_', ' ')}
                        <span className="sr-only">: {explainFlag(f)}</span>
                      </span>
                    ))}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <nav
        aria-label="Price table pages"
        className="mt-3 flex items-center justify-between text-xs"
      >
        <Button
          variant="secondary"
          className="px-2 py-1 text-xs"
          disabled={current === 0}
          onClick={() => setPage(current - 1)}
        >
          Previous
        </Button>
        <span>
          Page {current + 1} of {pages} · {sorted.length} days
        </span>
        <Button
          variant="secondary"
          className="px-2 py-1 text-xs"
          disabled={current >= pages - 1}
          onClick={() => setPage(current + 1)}
        >
          Next
        </Button>
      </nav>
    </div>
  )
}
