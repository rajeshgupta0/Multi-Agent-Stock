import type { FinancialsResponse } from '@/api/market'
import { Alert } from '@/components/ui/Alert'
import { formatDate } from '@/lib/format'
import { formatMoney, formatPrice, formatQuantity } from '@/lib/money'

import { explainStatementFlag } from './flags'

const ITEM_LABELS: Record<string, string> = {
  total_revenue: 'Total revenue',
  cost_of_revenue: 'Cost of revenue',
  gross_profit: 'Gross profit',
  operating_income: 'Operating income',
  ebitda: 'EBITDA',
  interest_expense: 'Interest expense',
  pretax_income: 'Pre-tax income',
  income_tax: 'Income tax',
  net_income: 'Net income',
  eps_basic: 'EPS (basic)',
  eps_diluted: 'EPS (diluted)',
  shares_diluted: 'Diluted shares',
  total_assets: 'Total assets',
  total_liabilities: 'Total liabilities',
  total_equity: 'Total equity',
  current_assets: 'Current assets',
  current_liabilities: 'Current liabilities',
  cash_and_equivalents: 'Cash & equivalents',
  total_debt: 'Total debt',
  long_term_debt: 'Long-term debt',
  short_term_debt: 'Short-term debt',
  inventory: 'Inventory',
  receivables: 'Receivables',
  operating_cash_flow: 'Operating cash flow',
  capital_expenditure: 'Capital expenditure',
  free_cash_flow: 'Free cash flow',
  investing_cash_flow: 'Investing cash flow',
  financing_cash_flow: 'Financing cash flow',
  dividends_paid: 'Dividends paid',
}

function formatItem(key: string, value: number, currency: string | null): string {
  if (key.startsWith('eps_')) return formatPrice(value, currency)
  if (key === 'shares_diluted') return formatQuantity(value, currency)
  return formatMoney(value, currency)
}

export function FinancialsTable({ data }: { data: FinancialsResponse }) {
  if (!data.available || data.periods.length === 0) {
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Not available{data.reason ? `: ${data.reason}` : ''}.
      </p>
    )
  }
  const currency = data.reported_currency
  return (
    <div className="space-y-3">
      {data.notes.map((n) => (
        <Alert key={n} kind="info">
          {n}
        </Alert>
      ))}
      <div className="overflow-x-auto">
        <table className="min-w-full text-sm">
          <caption className="sr-only">
            {data.statement} statement, {data.period}, values in {currency ?? 'an unknown currency'}
          </caption>
          <thead className="bg-slate-50 text-xs text-slate-600 dark:bg-slate-800/60 dark:text-slate-400">
            <tr>
              <th scope="col" className="px-3 py-2 text-left">
                {currency ? `In ${currency}` : 'Currency not available'}
              </th>
              {data.periods.map((p) => (
                <th
                  key={p.fiscal_period_end}
                  scope="col"
                  className="whitespace-nowrap px-3 py-2 text-right"
                >
                  {formatDate(p.fiscal_period_end)}
                  {p.validation_flags.length > 0 && (
                    <span
                      className="ml-1 cursor-help text-amber-600"
                      title={p.validation_flags.map(explainStatementFlag).join('\n')}
                    >
                      ⚠
                      <span className="sr-only">
                        : {p.validation_flags.map(explainStatementFlag).join('; ')}
                      </span>
                    </span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {data.canonical_items.map((key) => (
              <tr key={key}>
                <th scope="row" className="whitespace-nowrap px-3 py-1.5 text-left font-normal">
                  {ITEM_LABELS[key] ?? key}
                </th>
                {data.periods.map((p) => {
                  const value = p.items[key]
                  const derived = p.derived_items[key]
                  return (
                    <td
                      key={p.fiscal_period_end}
                      className="whitespace-nowrap px-3 py-1.5 text-right tabular-nums"
                    >
                      {value === null || value === undefined ? (
                        <span className="italic text-slate-600 dark:text-slate-400">Not available</span>
                      ) : (
                        <>
                          {formatItem(key, value, currency)}
                          {derived && (
                            <span
                              className="ml-1 cursor-help rounded bg-sky-100 px-1 text-[10px] font-medium text-sky-800 dark:bg-sky-950 dark:text-sky-200"
                              title={`Derived: ${derived.formula}`}
                            >
                              derived<span className="sr-only">: {derived.formula}</span>
                            </span>
                          )}
                        </>
                      )}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-slate-600 dark:text-slate-400">
        Values as reported ({data.unit}, scale {data.scale}). Amounts in lakh (L) / crore (Cr) for
        INR and M / B for USD.
      </p>
    </div>
  )
}
