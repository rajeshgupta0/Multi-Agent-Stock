import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { ApiError } from '@/api/client'
import {
  getWatchlist,
  removeFromWatchlist,
  updateWatchlistNote,
  watchlistKey,
} from '@/api/userData'
import { getWorkspaceSummary, workspaceKey, type WatchlistCard } from '@/api/workspace'
import { PageHeader } from '@/components/layout/WorkspaceLayout'
import { Alert } from '@/components/ui/Alert'
import { Button, Spinner } from '@/components/ui/Button'
import { inputClass } from '@/components/ui/styles'
import { StartResearchButton } from '@/features/research/StartResearchButton'
import { EXCHANGE_LABEL, formatDate, formatDateTime } from '@/lib/format'
import { formatPrice } from '@/lib/money'
import { toast } from '@/store/toast'
import type { WatchlistItem } from '@/types/api'

function NoteCell({ item }: { item: WatchlistItem }) {
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(item.note ?? '')
  const save = useMutation({
    mutationFn: () => updateWatchlistNote(item.id, value.trim() || null),
    onSuccess: () => {
      setEditing(false)
      void queryClient.invalidateQueries({ queryKey: watchlistKey })
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Could not save the note'),
  })
  if (!editing) {
    return (
      <button
        type="button"
        onClick={() => setEditing(true)}
        className="text-left text-sm text-slate-700 hover:underline dark:text-slate-300"
        aria-label={`Edit note for ${item.security.symbol}`}
      >
        {item.note || <span className="text-slate-600 dark:text-slate-400">Add note</span>}
      </button>
    )
  }
  return (
    <form
      className="flex gap-1"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
    >
      <label className="sr-only" htmlFor={`note-${item.id}`}>
        Note for {item.security.symbol}
      </label>
      <input
        id={`note-${item.id}`}
        autoFocus
        maxLength={1000}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => e.key === 'Escape' && setEditing(false)}
        className={`${inputClass(false)} py-1`}
      />
      <Button type="submit" variant="secondary" loading={save.isPending} className="px-2 py-1">
        Save
      </Button>
    </form>
  )
}

function LastPrice({ card }: { card: WatchlistCard | undefined }) {
  if (!card || card.last_close === null) return <>Not available</>
  return (
    <span title={`${card.source}, retrieved ${formatDateTime(card.retrieved_at)}`}>
      {formatPrice(card.last_close, card.currency)}
      <span className="block text-xs text-slate-600 dark:text-slate-400">
        {formatDate(card.last_trade_date)}
      </span>
    </span>
  )
}

export function WatchlistPage() {
  const queryClient = useQueryClient()
  const summary = useQuery({ queryKey: workspaceKey, queryFn: getWorkspaceSummary })
  const cards = new Map((summary.data?.watchlist ?? []).map((c) => [c.item_id, c]))
  const { data, isPending, isError, error } = useQuery({
    queryKey: watchlistKey,
    queryFn: getWatchlist,
  })
  const remove = useMutation({
    mutationFn: (item: WatchlistItem) => removeFromWatchlist(item.id),
    onSuccess: (_, item) => toast.success(`Removed ${item.security.symbol} from your watchlist`),
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Could not remove the item'),
    onSettled: () => queryClient.invalidateQueries({ queryKey: watchlistKey }),
  })

  return (
    <div>
      <PageHeader title="Watchlist" description="Companies you are following." />
      {isPending && <Spinner label="Loading watchlist" />}
      {isError && (
        <Alert>
          {error instanceof ApiError ? error.message : 'Could not load your watchlist.'}
        </Alert>
      )}
      {data && data.length === 0 && (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
          <p className="font-medium">Your watchlist is empty.</p>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Use the star next to a search result to add a company.
          </p>
          <Link
            to="/workspace"
            className="mt-4 inline-block font-medium text-brand-700 hover:underline dark:text-brand-50"
          >
            Search companies
          </Link>
        </div>
      )}
      {data && data.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <table className="min-w-full text-sm">
            <caption className="sr-only">Your watchlist</caption>
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-600 dark:bg-slate-800/60 dark:text-slate-400">
              <tr>
                <th scope="col" className="px-3 py-2">
                  Symbol
                </th>
                <th scope="col" className="px-3 py-2">
                  Name
                </th>
                <th scope="col" className="px-3 py-2">
                  Exchange
                </th>
                <th scope="col" className="px-3 py-2">
                  Currency
                </th>
                <th scope="col" className="px-3 py-2">
                  Last price
                </th>
                <th scope="col" className="px-3 py-2">
                  Note
                </th>
                <th scope="col" className="px-3 py-2">
                  Added
                </th>
                <th scope="col" className="px-3 py-2">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {data.map((item) => (
                <tr key={item.id}>
                  <th scope="row" className="whitespace-nowrap px-3 py-2 font-semibold">
                    {item.security.symbol}
                  </th>
                  <td className="max-w-[14rem] truncate px-3 py-2">{item.security.name}</td>
                  <td className="px-3 py-2">{EXCHANGE_LABEL[item.security.exchange]}</td>
                  <td className="px-3 py-2">{item.security.currency}</td>
                  <td className="whitespace-nowrap px-3 py-2 tabular-nums">
                    <LastPrice card={cards.get(item.id)} />
                  </td>
                  <td className="px-3 py-2">
                    <NoteCell item={item} />
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">{formatDate(item.added_at)}</td>
                  <td className="px-3 py-2 text-right">
                    <div className="flex items-center justify-end gap-1">
                      <StartResearchButton
                        exchange={item.security.exchange}
                        symbol={item.security.symbol}
                        label="Research"
                        variant="secondary"
                        className="px-2 py-1 text-xs"
                      />
                      <Button
                        variant="ghost"
                        className="px-2 py-1 text-red-600 dark:text-red-400"
                        onClick={() => remove.mutate(item)}
                        disabled={remove.isPending}
                        aria-label={`Remove ${item.security.symbol} (${item.security.exchange}) from watchlist`}
                      >
                        Remove
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
