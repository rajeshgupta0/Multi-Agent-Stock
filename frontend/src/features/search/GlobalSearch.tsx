import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { useNavigate } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { searchSecurities } from '@/api/userData'
import { Spinner } from '@/components/ui/Button'
import { inputClass } from '@/components/ui/styles'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { EXCHANGE_LABEL } from '@/lib/format'
import { useStartResearch } from '@/features/research/useStartResearch'
import { stockPath } from '@/lib/paths'
import { useAuthStore } from '@/store/auth'
import type { Exchange } from '@/types/api'

import { addRecentSearch, readRecentSearches, type RecentSearch } from './recentSearches'

export const SEARCH_DEBOUNCE_MS = 300

interface Option {
  symbol: string
  exchange: Exchange
  name: string
  currency: string
}

function ExchangeBadge({ exchange }: { exchange: Exchange }) {
  return (
    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-700 dark:text-slate-200">
      {EXCHANGE_LABEL[exchange]}
    </span>
  )
}

/**
 * Company search combobox (WAI-ARIA combobox + listbox): debounced autocomplete,
 * ↑/↓ to move, Enter to open, Esc to close. Shows recent searches when the box is empty.
 */
export function GlobalSearch({
  variant = 'header',
  autoFocus = false,
}: {
  variant?: 'header' | 'hero'
  autoFocus?: boolean
}) {
  const navigate = useNavigate()
  const userId = useAuthStore((s) => s.user?.user_id)
  const id = useId()
  const listId = `${id}-listbox`
  const inputRef = useRef<HTMLInputElement>(null)
  const wrapperRef = useRef<HTMLDivElement>(null)

  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [recent, setRecent] = useState<RecentSearch[]>(() => readRecentSearches(userId))
  const query = useDebouncedValue(text.trim(), SEARCH_DEBOUNCE_MS)
  const typingAhead = text.trim() !== query

  const search = useQuery({
    queryKey: ['search', query],
    queryFn: () => searchSecurities(query),
    enabled: open && query.length > 0,
    staleTime: 60_000,
    retry: false,
  })

  const showingRecent = text.trim().length === 0
  const options: Option[] = useMemo(() => {
    if (showingRecent) return recent
    return (search.data?.results ?? []).map((r) => ({
      symbol: r.symbol,
      exchange: r.exchange,
      name: r.name,
      currency: r.currency,
    }))
  }, [showingRecent, recent, search.data])

  // Close when clicking outside.
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (!wrapperRef.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  const startResearch = useStartResearch()
  const research = (option: Option) => {
    setRecent(addRecentSearch(userId, option))
    setOpen(false)
    setText('')
    setActive(-1)
    startResearch.mutate({ exchange: option.exchange, symbol: option.symbol })
  }

  const choose = (option: Option) => {
    setRecent(addRecentSearch(userId, option))
    setOpen(false)
    setText('')
    setActive(-1)
    inputRef.current?.blur()
    navigate(stockPath(option.exchange, option.symbol))
  }

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      if (!open) setOpen(true)
      if (options.length) setActive((i) => (i + 1) % options.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      if (!open) setOpen(true)
      if (options.length) setActive((i) => (i <= 0 ? options.length - 1 : i - 1))
    } else if (e.key === 'Enter') {
      const option = options[active]
      if (open && option) {
        e.preventDefault()
        if (e.shiftKey) research(option)
        else choose(option)
      }
    } else if (e.key === 'Escape') {
      e.preventDefault()
      if (open) {
        setOpen(false)
        setActive(-1)
      } else {
        setText('')
      }
    }
  }

  const loading = !showingRecent && (typingAhead || search.isFetching)
  const error = search.error
  const unavailable = error instanceof ApiError && error.status === 503
  const activeId = active >= 0 && options[active] ? `${id}-opt-${active}` : undefined
  const panelVisible = open && (showingRecent ? recent.length > 0 : true)

  return (
    <div
      ref={wrapperRef}
      className={`relative ${variant === 'hero' ? 'w-full' : 'w-full max-w-md'}`}
    >
      <label htmlFor={`${id}-input`} className="sr-only">
        Search companies by name or ticker
      </label>
      <div className="relative">
        <svg
          aria-hidden="true"
          viewBox="0 0 24 24"
          className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        >
          <circle cx="11" cy="11" r="7" />
          <path d="m20 20-3.5-3.5" />
        </svg>
        <input
          ref={inputRef}
          id={`${id}-input`}
          type="text"
          role="combobox"
          autoComplete="off"
          spellCheck={false}
          autoFocus={autoFocus}
          aria-expanded={panelVisible}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={activeId}
          placeholder="Search a company, e.g. Infosys or INFY"
          value={text}
          maxLength={100}
          onChange={(e) => {
            setText(e.target.value)
            setOpen(true)
            setActive(-1)
          }}
          onFocus={() => setOpen(true)}
          onClick={() => setOpen(true)}
          onKeyDown={onKeyDown}
          className={`${inputClass(false)} pl-9 pr-9 ${variant === 'hero' ? 'py-3 text-base' : ''}`}
        />
        {loading && (
          <span className="absolute right-3 top-1/2 -translate-y-1/2 text-brand-700">
            <Spinner label="Searching" />
          </span>
        )}
      </div>

      {panelVisible && (
        <div className="absolute z-40 mt-1 w-full overflow-hidden rounded-md border border-slate-200 bg-white shadow-lg dark:border-slate-700 dark:bg-slate-800">
          {showingRecent && (
            <p className="px-3 pt-2 text-xs font-medium uppercase tracking-wide text-slate-600 dark:text-slate-400">
              Recent searches
            </p>
          )}
          <ul
            id={listId}
            role="listbox"
            aria-label="Search results"
            className="max-h-80 overflow-y-auto py-1"
          >
            {options.map((o, i) => (
              <li
                key={`${o.exchange}:${o.symbol}`}
                id={`${id}-opt-${i}`}
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => choose(o)}
                onMouseEnter={() => setActive(i)}
                className={`flex cursor-pointer items-center justify-between gap-3 px-3 py-2 text-sm ${
                  i === active ? 'bg-brand-50 dark:bg-slate-700' : ''
                }`}
              >
                <span className="min-w-0">
                  <span className="font-semibold">{o.symbol}</span>
                  <span className="ml-2 truncate text-slate-600 dark:text-slate-300">{o.name}</span>
                </span>
                <span className="flex shrink-0 items-center gap-1.5">
                  <ExchangeBadge exchange={o.exchange} />
                  <span className="text-xs text-slate-600 dark:text-slate-400">{o.currency}</span>
                  <button
                    type="button"
                    tabIndex={-1}
                    aria-label={`Start full research for ${o.symbol} (Shift+Enter)`}
                    onClick={(e) => {
                      e.stopPropagation()
                      research(o)
                    }}
                    className="rounded border border-brand-600 px-1.5 py-0.5 text-xs font-medium text-brand-700 hover:bg-brand-50 dark:text-brand-50 dark:hover:bg-slate-600"
                  >
                    Research
                  </button>
                </span>
              </li>
            ))}
          </ul>
          {!showingRecent && !loading && !error && search.data && options.length === 0 && (
            <p className="px-3 py-3 text-sm text-slate-600 dark:text-slate-300" role="status">
              {search.data.message ??
                `No company found for '${query}'. Check the spelling or try the ticker symbol.`}
            </p>
          )}
          {!showingRecent && error && !loading && (
            <div className="flex items-center justify-between gap-3 px-3 py-3 text-sm" role="alert">
              <span className="text-red-700 dark:text-red-300">
                {unavailable
                  ? 'Market data providers are unavailable right now.'
                  : error instanceof ApiError
                    ? error.message
                    : 'Search failed.'}
              </span>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => void search.refetch()}
                className="rounded-md border border-slate-300 px-2 py-1 text-xs font-medium hover:bg-slate-50 dark:border-slate-600 dark:hover:bg-slate-700"
              >
                Retry
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
