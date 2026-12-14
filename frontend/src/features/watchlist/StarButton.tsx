import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { addToWatchlist, getWatchlist, removeFromWatchlist, watchlistKey } from '@/api/userData'
import { toast } from '@/store/toast'
import type { Exchange } from '@/types/api'

interface StarButtonProps {
  securityId: string | null
  symbol: string
  exchange: Exchange
  className?: string
}

/** Reusable "Add to watchlist" toggle (search results now, stock pages later). */
export function StarButton({ securityId, symbol, exchange, className = '' }: StarButtonProps) {
  const queryClient = useQueryClient()
  const { data: items, isPending } = useQuery({ queryKey: watchlistKey, queryFn: getWatchlist })
  const existing = items?.find(
    (i) =>
      (securityId && i.security.security_id === securityId) ||
      (i.security.symbol === symbol && i.security.exchange === exchange),
  )
  const label = `${symbol} (${exchange})`

  const mutation = useMutation({
    mutationFn: async () => {
      if (existing) await removeFromWatchlist(existing.id)
      else await addToWatchlist(securityId ? { security_id: securityId } : { symbol, exchange })
    },
    onSuccess: () => {
      toast.success(
        existing ? `Removed ${label} from your watchlist` : `Added ${label} to your watchlist`,
      )
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : 'Could not update your watchlist')
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: watchlistKey }),
  })

  const active = Boolean(existing)
  return (
    <button
      type="button"
      onClick={() => mutation.mutate()}
      disabled={isPending || mutation.isPending}
      aria-pressed={active}
      aria-label={active ? `Remove ${label} from watchlist` : `Add ${label} to watchlist`}
      title={active ? 'Remove from watchlist' : 'Add to watchlist'}
      className={`rounded-md p-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 disabled:opacity-50 ${
        active ? 'text-amber-500' : 'text-slate-400 hover:text-amber-500'
      } ${className}`}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        className="h-5 w-5"
        fill={active ? 'currentColor' : 'none'}
        stroke="currentColor"
        strokeWidth="2"
      >
        <path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9z" />
      </svg>
    </button>
  )
}
