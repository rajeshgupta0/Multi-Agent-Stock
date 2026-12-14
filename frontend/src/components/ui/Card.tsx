import type { HTMLAttributes, ReactNode } from 'react'

export function Card({
  title,
  actions,
  children,
  className = '',
  headingLevel = 2,
  ...rest
}: {
  title?: ReactNode
  actions?: ReactNode
  children: ReactNode
  className?: string
  headingLevel?: 2 | 3
} & Omit<HTMLAttributes<HTMLElement>, 'title'>) {
  const Heading = headingLevel === 2 ? 'h2' : 'h3'
  return (
    <section
      className={`rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5 dark:border-slate-800 dark:bg-slate-900 ${className}`}
      {...rest}
    >
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title ? <Heading className="text-base font-semibold">{title}</Heading> : <span />}
          {actions}
        </div>
      )}
      {children}
    </section>
  )
}
