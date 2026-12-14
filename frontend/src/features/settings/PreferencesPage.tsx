import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId } from 'react'

import { ApiError } from '@/api/client'
import { getPreferences, preferencesKey, putPreferences } from '@/api/userData'
import { Alert } from '@/components/ui/Alert'
import { Spinner } from '@/components/ui/Button'
import { inputClass } from '@/components/ui/styles'
import { EXCHANGE_LABEL, formatDateTime } from '@/lib/format'
import { toast } from '@/store/toast'
import {
  ANALYSIS_PERIODS,
  EXCHANGES,
  type AnalysisPeriod,
  type Exchange,
  type Preferences,
  type PreferencesInput,
} from '@/types/api'

const MARKET_GROUPS: { label: string; exchanges: Exchange[] }[] = [
  { label: 'India', exchanges: ['NSE', 'BSE'] },
  { label: 'United States', exchanges: ['NYSE', 'NASDAQ'] },
]

const PERIOD_LABEL: Record<AnalysisPeriod, string> = {
  '1M': '1 month',
  '3M': '3 months',
  '6M': '6 months',
  '1Y': '1 year',
  '3Y': '3 years',
  '5Y': '5 years',
}

function toInput(p: Preferences): PreferencesInput {
  const { updated_at: _ignored, onboarded_at: _onboarded, ...rest } = p
  return rest
}

export function PreferencesPage() {
  const queryClient = useQueryClient()
  const defaultId = useId()
  const periodId = useId()
  const { data, isPending, isError } = useQuery({
    queryKey: preferencesKey,
    queryFn: getPreferences,
  })

  const save = useMutation({
    mutationFn: putPreferences,
    // Optimistic: show the change immediately, roll back if the server rejects it.
    onMutate: async (next) => {
      await queryClient.cancelQueries({ queryKey: preferencesKey })
      const previous = queryClient.getQueryData<Preferences>(preferencesKey)
      if (previous) queryClient.setQueryData<Preferences>(preferencesKey, { ...previous, ...next })
      return { previous }
    },
    onError: (error, _next, context) => {
      if (context?.previous) queryClient.setQueryData(preferencesKey, context.previous)
      toast.error(error instanceof ApiError ? error.message : 'Could not save your preferences')
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(preferencesKey, saved)
      void queryClient.invalidateQueries({ queryKey: ['search'] })
    },
  })

  if (isPending) return <Spinner label="Loading preferences" />
  if (isError || !data) return <Alert>Could not load your preferences.</Alert>

  const update = (patch: Partial<PreferencesInput>) => {
    const next = { ...toInput(data), ...patch }
    if (next.default_exchange && !next.preferred_markets.includes(next.default_exchange)) {
      next.default_exchange = null
    }
    save.mutate(next)
  }

  const toggleMarket = (exchange: Exchange, checked: boolean) => {
    const set = new Set(data.preferred_markets)
    if (checked) set.add(exchange)
    else set.delete(exchange)
    update({ preferred_markets: EXCHANGES.filter((e) => set.has(e)) })
  }

  return (
    <div className="space-y-6 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6 dark:border-slate-800 dark:bg-slate-900">
      <fieldset>
        <legend className="text-lg font-semibold">Markets</legend>
        <p className="mb-3 text-sm text-slate-600 dark:text-slate-400">
          Company search covers these markets unless you choose otherwise.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          {MARKET_GROUPS.map((group) => (
            <fieldset
              key={group.label}
              className="rounded-md border border-slate-200 p-3 dark:border-slate-700"
            >
              <legend className="px-1 text-sm font-medium">{group.label}</legend>
              {group.exchanges.map((ex) => {
                const checked = data.preferred_markets.includes(ex)
                const onlyOne = checked && data.preferred_markets.length === 1
                return (
                  <label key={ex} className="flex items-center gap-2 py-1 text-sm">
                    <input
                      type="checkbox"
                      className="h-4 w-4 accent-brand-700"
                      checked={checked}
                      disabled={onlyOne}
                      onChange={(e) => toggleMarket(ex, e.target.checked)}
                      aria-describedby={onlyOne ? 'market-min-hint' : undefined}
                    />
                    {EXCHANGE_LABEL[ex]}
                  </label>
                )
              })}
            </fieldset>
          ))}
        </div>
        <p id="market-min-hint" className="mt-2 text-xs text-slate-600 dark:text-slate-400">
          At least one market must stay selected.
        </p>
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={defaultId} className="mb-1 block text-sm font-medium">
            Default exchange
          </label>
          <select
            id={defaultId}
            className={inputClass(false)}
            value={data.default_exchange ?? ''}
            onChange={(e) =>
              update({ default_exchange: (e.target.value || null) as Exchange | null })
            }
          >
            <option value="">No default</option>
            {data.preferred_markets.map((ex) => (
              <option key={ex} value={ex}>
                {EXCHANGE_LABEL[ex]}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={periodId} className="mb-1 block text-sm font-medium">
            Analysis period
          </label>
          <select
            id={periodId}
            className={inputClass(false)}
            value={data.analysis_period}
            onChange={(e) => update({ analysis_period: e.target.value as AnalysisPeriod })}
          >
            {ANALYSIS_PERIODS.map((p) => (
              <option key={p} value={p}>
                {PERIOD_LABEL[p]}
              </option>
            ))}
          </select>
        </div>
      </div>

      <p className="text-xs text-slate-600 dark:text-slate-400" aria-live="polite">
        {save.isPending
          ? 'Saving…'
          : `Saved automatically · last updated ${formatDateTime(data.updated_at)}`}
      </p>
    </div>
  )
}
