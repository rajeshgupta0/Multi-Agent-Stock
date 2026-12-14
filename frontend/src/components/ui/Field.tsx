import { forwardRef, useId, useState, type InputHTMLAttributes, type ReactNode } from 'react'

import { inputClass } from './styles'

interface FieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string
  error?: string | undefined
  hint?: ReactNode
  optional?: boolean
}

/** Labelled input with inline error wired up via aria-invalid / aria-describedby. */
export const TextField = forwardRef<HTMLInputElement, FieldProps>(function TextField(
  { label, error, hint, optional, id, className, ...props },
  ref,
) {
  const autoId = useId()
  const inputId = id ?? autoId
  const errorId = `${inputId}-error`
  const hintId = `${inputId}-hint`
  const describedBy = [error ? errorId : null, hint ? hintId : null].filter(Boolean).join(' ')
  return (
    <div className={className}>
      <label htmlFor={inputId} className="mb-1 block text-sm font-medium">
        {label}
        {optional && <span className="ml-1 font-normal text-slate-600 dark:text-slate-400">(optional)</span>}
      </label>
      <input
        ref={ref}
        id={inputId}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy || undefined}
        className={inputClass(Boolean(error))}
        {...props}
      />
      {hint && (
        <div id={hintId} className="mt-1 text-xs text-slate-600 dark:text-slate-400">
          {hint}
        </div>
      )}
      {error && (
        <p id={errorId} className="mt-1 text-sm text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </div>
  )
})

/** Password input with a show/hide toggle. */
export const PasswordField = forwardRef<HTMLInputElement, Omit<FieldProps, 'type'>>(
  function PasswordField({ label, error, hint, id, className, ...props }, ref) {
    const autoId = useId()
    const inputId = id ?? autoId
    const [visible, setVisible] = useState(false)
    const errorId = `${inputId}-error`
    const hintId = `${inputId}-hint`
    const describedBy = [error ? errorId : null, hint ? hintId : null].filter(Boolean).join(' ')
    return (
      <div className={className}>
        <label htmlFor={inputId} className="mb-1 block text-sm font-medium">
          {label}
        </label>
        <div className="relative">
          <input
            ref={ref}
            id={inputId}
            type={visible ? 'text' : 'password'}
            aria-invalid={error ? true : undefined}
            aria-describedby={describedBy || undefined}
            className={`${inputClass(Boolean(error))} pr-16`}
            {...props}
          />
          <button
            type="button"
            onClick={() => setVisible((v) => !v)}
            aria-controls={inputId}
            aria-pressed={visible}
            aria-label={visible ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
            className="absolute inset-y-0 right-0 px-3 text-xs font-medium text-brand-700 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:text-brand-50"
          >
            {visible ? 'Hide' : 'Show'}
          </button>
        </div>
        {hint && (
          <div id={hintId} className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            {hint}
          </div>
        )}
        {error && (
          <p id={errorId} className="mt-1 text-sm text-red-600 dark:text-red-400">
            {error}
          </p>
        )}
      </div>
    )
  },
)
