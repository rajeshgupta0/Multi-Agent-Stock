import type { ProfileResponse } from '@/api/market'
import { formatMoney, formatQuantity } from '@/lib/money'

import { NotAvailable } from './common'

export function ProfileCard({ data }: { data: ProfileResponse }) {
  if (!data.available || !data.profile) {
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Company profile not available{data.reason ? ` (${data.reason})` : ''}.
      </p>
    )
  }
  const p = data.profile
  const rows: [string, React.ReactNode][] = [
    ['Sector', p.sector ?? <NotAvailable />],
    ['Industry', p.industry ?? <NotAvailable />],
    ['Country', p.country ?? <NotAvailable />],
    [
      'Website',
      p.website ? (
        <a
          href={p.website}
          target="_blank"
          rel="noreferrer noopener"
          className="text-brand-700 underline dark:text-brand-50"
        >
          {p.website.replace(/^https?:\/\//, '')}
        </a>
      ) : (
        <NotAvailable />
      ),
    ],
    ['Employees', p.employees !== null ? p.employees.toLocaleString() : <NotAvailable />],
    [
      `Market cap (${p.currency})`,
      p.market_cap !== null ? formatMoney(p.market_cap, p.currency) : <NotAvailable />,
    ],
    [
      'Shares outstanding',
      p.shares_outstanding !== null ? (
        formatQuantity(p.shares_outstanding, p.currency)
      ) : (
        <NotAvailable />
      ),
    ],
  ]
  return (
    <div className="space-y-4">
      {p.description ? (
        <p className="line-clamp-6 text-sm text-slate-700 dark:text-slate-300">{p.description}</p>
      ) : (
        <p className="text-sm">
          Description: <NotAvailable />
        </p>
      )}
      <dl className="grid grid-cols-1 gap-y-2 text-sm">
        {rows.map(([label, value]) => (
          <div
            key={label}
            className="flex justify-between gap-3 border-b border-slate-100 pb-1 dark:border-slate-800"
          >
            <dt className="text-slate-600 dark:text-slate-400">{label}</dt>
            <dd className="text-right">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
