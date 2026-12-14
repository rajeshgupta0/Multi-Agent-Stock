import { passwordStrength } from './schemas'

const barColors = ['bg-slate-300', 'bg-red-500', 'bg-amber-500', 'bg-lime-500', 'bg-emerald-600']

export function PasswordStrengthHint({ password }: { password: string }) {
  if (!password) {
    return <span>At least 8 characters, with a letter and a digit.</span>
  }
  const { score, label, missing } = passwordStrength(password)
  return (
    <span className="block" aria-live="polite">
      <span className="mb-1 flex gap-1" aria-hidden="true">
        {[1, 2, 3, 4].map((i) => (
          <span
            key={i}
            className={`h-1 flex-1 rounded ${i <= score ? barColors[score] : 'bg-slate-200 dark:bg-slate-700'}`}
          />
        ))}
      </span>
      <span>
        Strength: <strong>{label}</strong>
        {missing.length > 0 && <> · Needs {missing.join(', ')}</>}
      </span>
    </span>
  )
}
