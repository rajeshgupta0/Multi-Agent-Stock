import { Skeleton } from '@/components/ui/Skeleton'

/** Shown while a lazily loaded route chunk downloads. */
export function RouteFallback() {
  return (
    <div className="space-y-3" aria-busy="true">
      <Skeleton className="h-8 w-1/3" label="Loading page" />
      <Skeleton className="h-4 w-2/3" />
      <Skeleton className="h-40 w-full" />
    </div>
  )
}
