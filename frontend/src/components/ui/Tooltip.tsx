import { useId, useState, type ReactNode } from 'react'

/**
 * Accessible tooltip: shown on hover and keyboard focus, dismissed with Escape, and linked to
 * its trigger with aria-describedby. The trigger is a button so it is keyboard reachable.
 */
export function Tooltip({
  content,
  label,
  children,
}: {
  content: ReactNode
  /** Accessible name of the trigger button. */
  label: string
  children?: ReactNode
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  return (
    <span className="relative inline-flex">
      <button
        type="button"
        aria-label={label}
        aria-describedby={open ? id : undefined}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setOpen(false)
        }}
        className="inline-flex h-5 min-w-5 items-center justify-center rounded-full text-xs text-slate-600 hover:text-slate-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:text-slate-300"
      >
        {children ?? <span aria-hidden="true">ⓘ</span>}
      </button>
      {open && (
        <span
          role="tooltip"
          id={id}
          className="absolute bottom-full left-1/2 z-40 mb-2 w-64 -translate-x-1/2 rounded-md bg-slate-900 px-3 py-2 text-xs leading-snug text-white shadow-lg dark:bg-slate-100 dark:text-slate-900"
        >
          {content}
        </span>
      )}
    </span>
  )
}
