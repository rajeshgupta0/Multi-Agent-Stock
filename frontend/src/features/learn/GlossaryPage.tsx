import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { DISCLAIMER } from '@/lib/constants'

import { GLOSSARY } from './glossary'

export function GlossaryPage() {
  return (
    <div>
      <PageHeader
        title="Glossary"
        description="Plain-language explanations of the measures used in StockSage reports."
      />
      <nav aria-label="Glossary terms" className="mb-6 flex flex-wrap gap-2">
        {GLOSSARY.map((g) => (
          <a
            key={g.id}
            href={`#${g.id}`}
            className="rounded-full border border-slate-300 px-3 py-1 text-sm hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            {g.term}
          </a>
        ))}
      </nav>
      <dl className="space-y-4">
        {GLOSSARY.map((g) => (
          <div
            key={g.id}
            id={g.id}
            className="scroll-mt-20 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
          >
            <dt>
              <span className="text-lg font-semibold">{g.term}</span>{' '}
              <span className="text-sm text-slate-600 dark:text-slate-300">— {g.short}</span>
            </dt>
            <dd className="mt-1 text-sm leading-relaxed">
              {g.body}
              {g.example && (
                <p className="mt-2 text-slate-600 dark:text-slate-300">Example: {g.example}</p>
              )}
            </dd>
          </div>
        ))}
      </dl>
      <p role="note" className="mt-6 text-sm font-medium">
        {DISCLAIMER}
      </p>
    </div>
  )
}
