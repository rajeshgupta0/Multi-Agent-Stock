const inputBase =
  'block w-full rounded-md border bg-white px-3 py-2 text-sm text-slate-900 shadow-sm ' +
  'placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-brand-600 ' +
  'disabled:opacity-60 dark:bg-slate-900 dark:text-slate-100 dark:placeholder:text-slate-500'

export function inputClass(invalid: boolean): string {
  return `${inputBase} ${
    invalid ? 'border-red-500 dark:border-red-400' : 'border-slate-300 dark:border-slate-700'
  }`
}
