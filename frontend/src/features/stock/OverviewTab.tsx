import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { ApiError } from '@/api/client'
import {
  getFinancials,
  getPrices,
  getProfile,
  marketKeys,
  PERIODS,
  type Period,
  type PriceResponse,
  type StatementPeriod,
  type StatementType,
} from '@/api/market'
import { Alert } from '@/components/ui/Alert'
import { formatDate } from '@/lib/format'

import { Card, CardSkeleton, ProvenanceFooter } from './common'
import { DataQualityPanel } from './DataQualityPanel'
import { FinancialsTable } from './FinancialsTable'
import { OhlcvTable } from './OhlcvTable'
import { PriceChart } from './PriceChart'
import { ProfileCard } from './ProfileCard'
import { useRefresh } from './useRefresh'

const PRICE_STALE_MS = 5 * 60_000
const PROFILE_STALE_MS = 30 * 60_000
const FINANCIALS_STALE_MS = 60 * 60_000

function errorText(error: unknown, what: string): string {
  if (error instanceof ApiError && error.status === 503) {
    return `${what} is unavailable right now: the data provider could not be reached.`
  }
  return error instanceof ApiError ? error.message : `Could not load ${what.toLowerCase()}.`
}

export function SegmentedControl<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: readonly { value: T; label: string }[]
  value: T
  onChange: (v: T) => void
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="inline-flex rounded-md border border-slate-300 p-0.5 dark:border-slate-700"
    >
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          onClick={() => onChange(o.value)}
          className={`rounded px-2.5 py-1 text-xs font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 ${
            o.value === value
              ? 'bg-brand-700 text-white'
              : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function PeriodSelector({
  value,
  onChange,
}: {
  value: Period
  onChange: (p: Period) => void
}) {
  return (
    <SegmentedControl
      label="Price period"
      options={PERIODS.map((p) => ({ value: p, label: p }))}
      value={value}
      onChange={onChange}
    />
  )
}

export function PricesSection({
  exchange,
  symbol,
  period,
  onPeriodChange,
}: {
  exchange: string
  symbol: string
  period: Period
  onPeriodChange: (p: Period) => void
}) {
  const key = marketKeys.prices(exchange, symbol, period)
  const prices = useQuery({
    queryKey: key,
    queryFn: () => getPrices(exchange, symbol, period),
    staleTime: PRICE_STALE_MS,
    placeholderData: keepPreviousData,
    retry: false,
  })
  const { refresh, refreshing } = useRefresh<PriceResponse>(key, () =>
    getPrices(exchange, symbol, period, true),
  )
  const data = prices.data
  const footer = data && (
    <ProvenanceFooter
      provenance={data.provenance}
      lastTradingDay={data.freshness.last_trade_date}
      isStale={data.freshness.is_stale}
      servedFrom={data.served_from}
      onRefresh={() => void refresh()}
      refreshing={refreshing}
    />
  )

  return (
    <>
      <Card
        title="Price history"
        actions={<PeriodSelector value={period} onChange={onPeriodChange} />}
        footer={footer}
      >
        {prices.isPending && <CardSkeleton label="Loading prices" lines={8} />}
        {prices.isError && <Alert>{errorText(prices.error, 'Price data')}</Alert>}
        {data && (
          <div aria-busy={prices.isFetching} className="space-y-2">
            {data.notes.map((n) => (
              <Alert key={n} kind="info">
                {n}
              </Alert>
            ))}
            <PriceChart bars={data.bars} currency={data.currency} symbol={symbol} />
            <p className="text-xs text-slate-600 dark:text-slate-400">
              {data.price_basis === 'raw' ? 'Raw (unadjusted) prices' : 'Adjusted prices'} in{' '}
              {data.currency}. Past prices only; not a forecast.
            </p>
          </div>
        )}
      </Card>

      {data && (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <Card title="Daily prices (OHLCV)" footer={footer}>
              <OhlcvTable bars={data.bars} currency={data.currency} />
            </Card>
          </div>
          <Card title="Data quality" footer={footer}>
            <DataQualityPanel report={data.validation} />
          </Card>
        </div>
      )}
    </>
  )
}

export function ProfileSection({ exchange, symbol }: { exchange: string; symbol: string }) {
  const key = marketKeys.profile(exchange, symbol)
  const profile = useQuery({
    queryKey: key,
    queryFn: () => getProfile(exchange, symbol),
    staleTime: PROFILE_STALE_MS,
    retry: false,
  })
  const { refresh, refreshing } = useRefresh(key, () => getProfile(exchange, symbol, true))
  return (
    <Card
      title="Company profile"
      footer={
        profile.data && (
          <ProvenanceFooter
            provenance={profile.data.provenance}
            isStale={profile.data.freshness?.is_stale ?? false}
            servedFrom={profile.data.served_from}
            onRefresh={() => void refresh()}
            refreshing={refreshing}
          />
        )
      }
    >
      {profile.isPending && <CardSkeleton label="Loading company profile" />}
      {profile.isError && <Alert>{errorText(profile.error, 'Company profile')}</Alert>}
      {profile.data && <ProfileCard data={profile.data} />}
    </Card>
  )
}

const STATEMENTS = [
  { value: 'income', label: 'Income' },
  { value: 'balance', label: 'Balance sheet' },
  { value: 'cashflow', label: 'Cash flow' },
] as const
const STATEMENT_PERIODS = [
  { value: 'annual', label: 'Annual' },
  { value: 'quarterly', label: 'Quarterly' },
] as const

export function FinancialsSection({ exchange, symbol }: { exchange: string; symbol: string }) {
  const [statement, setStatement] = useState<StatementType>('income')
  const [period, setPeriod] = useState<StatementPeriod>('annual')
  const key = marketKeys.financials(exchange, symbol, statement, period)
  const financials = useQuery({
    queryKey: key,
    queryFn: () => getFinancials(exchange, symbol, statement, period),
    staleTime: FINANCIALS_STALE_MS,
    placeholderData: keepPreviousData,
    retry: false,
  })
  const { refresh, refreshing } = useRefresh(key, () =>
    getFinancials(exchange, symbol, statement, period, true),
  )
  const data = financials.data
  const latest = data?.periods[0]?.fiscal_period_end
  return (
    <Card
      title="Financial statements"
      actions={
        <div className="flex flex-wrap gap-2">
          <SegmentedControl
            label="Statement"
            options={STATEMENTS}
            value={statement}
            onChange={setStatement}
          />
          <SegmentedControl
            label="Reporting period"
            options={STATEMENT_PERIODS}
            value={period}
            onChange={setPeriod}
          />
        </div>
      }
      footer={
        data && (
          <ProvenanceFooter
            provenance={data.provenance}
            extra={latest ? <> · Latest period: {formatDate(latest)}</> : null}
            isStale={data.served_from === 'stale_cache'}
            servedFrom={data.served_from}
            onRefresh={() => void refresh()}
            refreshing={refreshing}
          />
        )
      }
    >
      {financials.isPending && <CardSkeleton label="Loading financial statements" lines={10} />}
      {financials.isError && <Alert>{errorText(financials.error, 'Financial statements')}</Alert>}
      {data && (
        <div aria-busy={financials.isFetching}>
          <FinancialsTable data={data} />
        </div>
      )}
    </Card>
  )
}
