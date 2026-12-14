/** Loading placeholder. The pulse animation is disabled under prefers-reduced-motion. */
export function Skeleton({
  className = 'h-4 w-full',
  label,
}: {
  className?: string
  label?: string
}) {
  return (
    <div
      role={label ? 'status' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={`animate-pulse rounded bg-slate-200 motion-reduce:animate-none dark:bg-slate-800 ${className}`}
    />
  )
}
