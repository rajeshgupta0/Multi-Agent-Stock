import { useState } from 'react'
import { Link } from 'react-router-dom'

import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { DISCLAIMER } from '@/lib/constants'

// The calculation reference is the project's own docs/calculations.md, bundled at build time
// so the in-app methodology always matches the code it was built with.
import calculations from '../../../../docs/calculations.md?raw'

import { Markdown } from './Markdown'

const AGENTS = [
  [
    'Fundamental',
    'Ratios from reported financial statements (P/E, P/B, ROE, margins, leverage), their history and a peer comparison.',
  ],
  [
    'Technical',
    'Indicators computed from daily prices (SMA, EMA, RSI, MACD, historical volatility) and a description of the past trend.',
  ],
  [
    'News & Sentiment',
    'Recent articles and official announcements, the tone of each (FinBERT), corporate events and conflicting reports.',
  ],
  [
    'Risk',
    'Volatility, drawdown, Value at Risk, beta against the market index, risk flags and cross-agent conflicts.',
  ],
  [
    'Supervisor',
    'Merges the four outputs into themes, keeps every source link and conflict, and writes a summary only from those findings.',
  ],
] as const

export function AboutPage() {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-6">
      <PageHeader
        title="About & methodology"
        description="How StockSage collects data, what each agent computes, and where the formulas are documented."
      />
      <section aria-labelledby="principles" className="space-y-2 text-sm leading-relaxed">
        <h2 id="principles" className="text-lg font-semibold">
          Principles
        </h2>
        <ul className="list-disc space-y-1 pl-6">
          <li>
            Every number is computed in Python from retrieved data; the language model only explains
            numbers it is given.
          </li>
          <li>
            Every value carries its source and the time it was retrieved, separate from the trading
            or publication date.
          </li>
          <li>
            Missing data is shown as “Not available” with the reason. Nothing is estimated or filled
            in.
          </li>
          <li>Prices are never mixed across currencies (INR for NSE/BSE, USD for NYSE/Nasdaq).</li>
          <li>
            Indicators and risk metrics describe the past. StockSage gives no predictions, price
            targets or buy/sell/hold advice.
          </li>
        </ul>
      </section>
      <section aria-labelledby="agents" className="space-y-2">
        <h2 id="agents" className="text-lg font-semibold">
          The agents
        </h2>
        <dl className="grid gap-3 sm:grid-cols-2">
          {AGENTS.map(([name, text]) => (
            <div
              key={name}
              className="rounded-lg border border-slate-200 p-3 dark:border-slate-800"
            >
              <dt className="font-medium">{name}</dt>
              <dd className="mt-1 text-sm text-slate-700 dark:text-slate-200">{text}</dd>
            </div>
          ))}
        </dl>
        <p className="text-sm">
          New to these terms? See the{' '}
          <Link to="/glossary" className="text-brand-700 underline dark:text-brand-50">
            glossary
          </Link>
          .
        </p>
      </section>
      <section aria-labelledby="calc" className="space-y-2">
        <h2 id="calc" className="text-lg font-semibold">
          Calculation reference
        </h2>
        <p className="text-sm">
          Every formula, period and threshold used by the agents (from{' '}
          <code>docs/calculations.md</code>).
        </p>
        <button
          type="button"
          aria-expanded={open}
          aria-controls="calc-doc"
          onClick={() => setOpen((o) => !o)}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          {open ? 'Hide calculation reference' : 'Show calculation reference'}
        </button>
        {open && (
          <div
            id="calc-doc"
            className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
          >
            <Markdown source={calculations} headingOffset={1} />
          </div>
        )}
      </section>
      <p
        role="note"
        className="rounded-md bg-slate-100 p-3 text-sm font-semibold dark:bg-slate-800"
      >
        {DISCLAIMER}
      </p>
    </div>
  )
}
