import { forwardRef, type ReactNode } from 'react'

type Kind = 'error' | 'success' | 'info'

const styles: Record<Kind, string> = {
  error:
    'border-red-200 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950/50 dark:text-red-200',
  success:
    'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-200',
  info: 'border-sky-200 bg-sky-50 text-sky-800 dark:border-sky-900 dark:bg-sky-950/50 dark:text-sky-200',
}

/** Banner for form-level / server messages. Focusable so it can receive focus on error. */
export const Alert = forwardRef<HTMLDivElement, { kind?: Kind; children: ReactNode }>(
  function Alert({ kind = 'error', children }, ref) {
    return (
      <div
        ref={ref}
        tabIndex={-1}
        role={kind === 'error' ? 'alert' : 'status'}
        className={`rounded-md border px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-brand-600 ${styles[kind]}`}
      >
        {children}
      </div>
    )
  },
)
