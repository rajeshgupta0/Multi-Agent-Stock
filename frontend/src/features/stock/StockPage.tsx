import { useQuery } from '@tanstack/react-query'
import { useRef, type KeyboardEvent } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { getPrices, getProfile, getSecurity, marketKeys, PERIODS, type Period } from '@/api/market'
import { getPreferences, preferencesKey } from '@/api/userData'
import { Alert } from '@/components/ui/Alert'
import { StarButton } from '@/features/watchlist/StarButton'
import { EXCHANGE_LABEL, formatDate } from '@/lib/format'
import { formatChange, formatPercent, formatPrice } from '@/lib/money'
import type { Exchange } from '@/types/api'

import { Skeleton } from './common'
import { FundamentalsTab } from '@/features/fundamental/FundamentalsTab'
import { NewsTab } from '@/features/news/NewsTab'
import { ReportTab } from '@/features/reports/ReportTab'
import { StartResearchButton } from '@/features/research/StartResearchButton'
import { RiskTab } from '@/features/risk/RiskTab'
import { TechnicalTab } from '@/features/technical/TechnicalTab'

import { FinancialsSection, PricesSection, ProfileSection } from './OverviewTab'

const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'technical', label: 'Technical' },
  { id: 'fundamentals', label: 'Fundamentals' },
  { id: 'news', label: 'News' },
  { id: 'risk', label: 'Risk' },
  { id: 'report', label: 'Report' },
] as const
type TabId = (typeof TABS)[number]['id']

function isPeriod(v: string | null): v is Period {
  return v !== null && (PERIODS as readonly string[]).includes(v)
}

function StockHeader({
  exchange,
  symbol,
  period,
}: {
  exchange: string
  symbol: string
  period: Period
}) {
  const security = useQuery({
    queryKey: marketKeys.security(exchange, symbol),
    queryFn: () => getSecurity(exchange, symbol),
    staleTime: 60 * 60_000,
    retry: false,
  })
  const profile = useQuery({
    queryKey: marketKeys.profile(exchange, symbol),
    queryFn: () => getProfile(exchange, symbol),
    staleTime: 30 * 60_000,
    retry: false,
    enabled: security.isSuccess,
  })
  const prices = useQuery({
    queryKey: marketKeys.prices(exchange, symbol, period),
    queryFn: () => getPrices(exchange, symbol, period),
    staleTime: 5 * 60_000,
    retry: false,
    enabled: security.isSuccess,
  })

  if (security.isPending) {
    return (
      <div role="status" aria-label="Loading company" className="space-y-2">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-4 w-96 max-w-full" />
      </div>
    )
  }
  if (security.isError) {
    const notFound = security.error instanceof ApiError && security.error.status === 404
    return (
      <div className="space-y-3">
        <Alert>
          {notFound
            ? `No listed company ${symbol.toUpperCase()} was found on ${exchange.toUpperCase()}.`
            : 'Could not load this company.'}
        </Alert>
        <Link
          to="/workspace"
          className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-50"
        >
          Back to search
        </Link>
      </div>
    )
  }

  const sec = security.data
  const p = profile.data?.profile
  const s = prices.data?.summary
  const up = (s?.change ?? 0) > 0
  const down = (s?.change ?? 0) < 0
  return (
    <header className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-bold tracking-tight">{p?.name ?? sec.name}</h1>
          <StarButton securityId={sec.security_id} symbol={sec.symbol} exchange={sec.exchange} />
          <StartResearchButton
            exchange={sec.exchange}
            symbol={sec.symbol}
            period={period}
            className="ml-1 px-3 py-1.5"
          />
        </div>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          <span className="font-semibold text-slate-800 dark:text-slate-200">{sec.symbol}</span>
          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium dark:bg-slate-800">
            {EXCHANGE_LABEL[sec.exchange as Exchange]}
          </span>
          <span>{sec.currency}</span>
          <span aria-hidden="true">·</span>
          <span>
            {p?.sector ?? sec.sector ?? 'Sector not available'}
            {(p?.industry ?? sec.industry) && <> / {p?.industry ?? sec.industry}</>}
          </span>
        </p>
      </div>
      <div className="text-left sm:text-right" aria-live="polite">
        {prices.isPending ? (
          <Skeleton className="h-10 w-40" />
        ) : s?.last_close != null ? (
          <>
            <p className="text-2xl font-bold tabular-nums">
              {formatPrice(s.last_close, sec.currency)}
            </p>
            <p
              className={`text-sm font-medium tabular-nums ${
                up
                  ? 'text-emerald-700 dark:text-emerald-400'
                  : down
                    ? 'text-red-700 dark:text-red-400'
                    : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              {s.change != null ? (
                <>
                  {formatChange(s.change, sec.currency)} ({formatPercent(s.change_pct)})
                </>
              ) : (
                'Change not available'
              )}
            </p>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Close on {formatDate(s.last_close_date)}
              {s.previous_close_date && <> vs {formatDate(s.previous_close_date)}</>}
            </p>
          </>
        ) : (
          <p className="text-sm text-slate-600 dark:text-slate-400">Last close not available</p>
        )}
      </div>
    </header>
  )
}

export function StockPage() {
  const { exchange = '', symbol = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  const preferences = useQuery({
    queryKey: preferencesKey,
    queryFn: getPreferences,
    staleTime: 5 * 60_000,
  })

  const tabParam = params.get('tab')
  const tab: TabId = TABS.some((t) => t.id === tabParam) ? (tabParam as TabId) : 'overview'
  const periodParam = params.get('period')
  const period: Period = isPeriod(periodParam)
    ? periodParam
    : (preferences.data?.analysis_period ?? '1Y')

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) next.set(k, v)
    setParams(next, { replace: true })
  }

  const onTabKey = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let next = -1
    if (e.key === 'ArrowRight') next = (index + 1) % TABS.length
    else if (e.key === 'ArrowLeft') next = (index - 1 + TABS.length) % TABS.length
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = TABS.length - 1
    const target = next >= 0 ? TABS[next] : undefined
    if (target) {
      e.preventDefault()
      update({ tab: target.id })
      tabRefs.current[next]?.focus()
    }
  }

  // Wait for preferences before choosing a default period, so the first fetch is the right one.
  const ready = isPeriod(periodParam) || !preferences.isPending

  return (
    <div className="space-y-6">
      <StockHeader exchange={exchange} symbol={symbol} period={period} />

      <div
        role="tablist"
        aria-label="Stock sections"
        className="flex gap-1 overflow-x-auto border-b border-slate-200 dark:border-slate-800"
      >
        {TABS.map((t, i) => (
          <button
            key={t.id}
            ref={(el) => {
              tabRefs.current[i] = el
            }}
            role="tab"
            id={`tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={`panel-${t.id}`}
            tabIndex={tab === t.id ? 0 : -1}
            onClick={() => update({ tab: t.id })}
            onKeyDown={(e) => onTabKey(e, i)}
            className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 ${
              tab === t.id
                ? 'border-brand-700 text-brand-900 dark:border-brand-50 dark:text-brand-50'
                : 'border-transparent text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="space-y-6">
        {tab === 'overview' ? (
          ready ? (
            <>
              <PricesSection
                exchange={exchange}
                symbol={symbol}
                period={period}
                onPeriodChange={(p) => update({ period: p })}
              />
              <div className="grid gap-6 lg:grid-cols-3">
                <ProfileSection exchange={exchange} symbol={symbol} />
                <div className="lg:col-span-2">
                  <FinancialsSection exchange={exchange} symbol={symbol} />
                </div>
              </div>
            </>
          ) : null
        ) : tab === 'technical' ? (
          ready ? (
            <TechnicalTab
              exchange={exchange}
              symbol={symbol}
              period={period}
              onPeriodChange={(p) => update({ period: p })}
            />
          ) : null
        ) : tab === 'news' ? (
          ready ? (
            <NewsTab exchange={exchange} symbol={symbol} />
          ) : null
        ) : tab === 'risk' ? (
          ready ? (
            <RiskTab
              exchange={exchange}
              symbol={symbol}
              period={period}
              onPeriodChange={(p) => update({ period: p })}
            />
          ) : null
        ) : tab === 'fundamentals' ? (
          ready ? (
            <FundamentalsTab
              exchange={exchange}
              symbol={symbol}
              period={period}
              onPeriodChange={(p) => update({ period: p })}
            />
          ) : null
        ) : ready ? (
          <ReportTab exchange={exchange} symbol={symbol} />
        ) : null}
      </div>
    </div>
  )
}
