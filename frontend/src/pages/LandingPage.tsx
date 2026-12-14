const AGENTS = [
  { name: 'Fundamental', text: 'Reads reported financial statements and ratios.' },
  { name: 'Technical', text: 'Describes past price and volume behaviour with indicators.' },
  { name: 'News & Sentiment', text: 'Summarises recent sourced news coverage.' },
  { name: 'Risk', text: 'Measures historical volatility and drawdowns.' },
] as const

export function LandingPage() {
  return (
    <div className="space-y-12">
      <section className="max-w-3xl space-y-4">
        <h1 className="text-4xl font-bold tracking-tight text-slate-900">
          Research listed companies with a team of AI agents
        </h1>
        <p className="text-lg text-slate-600">
          Search a company on NSE, BSE, NYSE or Nasdaq. StockSage gathers validated market data,
          four specialised agents analyse it, and a supervisor combines their findings into a
          sourced, timestamped research report saved to your history.
        </p>
      </section>

      <section aria-labelledby="agents-heading" className="space-y-4">
        <h2 id="agents-heading" className="text-xl font-semibold">
          How the analysis is built
        </h2>
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {AGENTS.map((agent) => (
            <li key={agent.name} className="rounded-lg border border-slate-200 bg-white p-4">
              <h3 className="font-medium text-brand-700">{agent.name} agent</h3>
              <p className="mt-1 text-sm text-slate-600">{agent.text}</p>
            </li>
          ))}
        </ul>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Every figure is computed from retrieved data and shown with its source and retrieval time.
          If a value is unavailable, the report says so.
        </p>
      </section>
    </div>
  )
}
