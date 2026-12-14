import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { getPreferences, preferencesKey, putPreferences } from '@/api/userData'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { EXCHANGE_LABEL } from '@/lib/format'
import { serverErrorMessage } from '@/lib/errors'
import { toast } from '@/store/toast'
import { ANALYSIS_PERIODS, EXCHANGES, type AnalysisPeriod, type Exchange } from '@/types/api'

/**
 * First-login onboarding: asks for preferred markets and the default analysis period, then
 * saves them as preferences (which marks onboarding done). "Skip" saves the defaults.
 */
export function OnboardingModal() {
  const queryClient = useQueryClient()
  const prefs = useQuery({ queryKey: preferencesKey, queryFn: getPreferences })
  const [markets, setMarkets] = useState<Exchange[] | null>(null)
  const [period, setPeriod] = useState<AnalysisPeriod | null>(null)
  const [dismissed, setDismissed] = useState(false)

  const save = useMutation({
    mutationFn: putPreferences,
    onSuccess: (saved) => {
      queryClient.setQueryData(preferencesKey, saved)
      setDismissed(true)
    },
    onError: (error) => toast.error(serverErrorMessage(error, 'Could not save your preferences.')),
  })

  const data = prefs.data
  // Only an explicit null means "not onboarded yet" (the server always sends the field).
  const open = !!data && data.onboarded_at === null && !dismissed
  if (!data || !open) return null

  const chosenMarkets = markets ?? data.preferred_markets
  const chosenPeriod = period ?? data.analysis_period
  const submit = (useDefaults: boolean) =>
    save.mutate({
      preferred_markets: useDefaults ? data.preferred_markets : chosenMarkets,
      default_exchange: data.default_exchange,
      analysis_period: useDefaults ? data.analysis_period : chosenPeriod,
      price_interval: data.price_interval,
      theme: data.theme,
    })

  return (
    <Modal
      open
      title="Welcome to StockSage"
      description="Two quick choices so searches and analyses start where you want. You can change them later in Settings → Preferences."
      onClose={() => submit(true)}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          submit(false)
        }}
        className="space-y-5"
      >
        <fieldset>
          <legend className="text-sm font-medium">Preferred markets</legend>
          <div className="mt-2 grid grid-cols-2 gap-2">
            {EXCHANGES.map((ex) => {
              const checked = chosenMarkets.includes(ex)
              return (
                <label
                  key={ex}
                  className="flex items-center gap-2 rounded-md border border-slate-200 p-2 text-sm dark:border-slate-700"
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      setMarkets(
                        checked ? chosenMarkets.filter((m) => m !== ex) : [...chosenMarkets, ex],
                      )
                    }
                  />
                  {EXCHANGE_LABEL[ex] ?? ex}
                </label>
              )
            })}
          </div>
          {chosenMarkets.length === 0 && (
            <p role="alert" className="mt-1 text-sm text-red-700 dark:text-red-300">
              Choose at least one market.
            </p>
          )}
        </fieldset>
        <fieldset>
          <legend className="text-sm font-medium">Default analysis period</legend>
          <div className="mt-2 flex flex-wrap gap-2">
            {ANALYSIS_PERIODS.map((p) => (
              <label
                key={p}
                className="flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-sm dark:border-slate-700"
              >
                <input
                  type="radio"
                  name="onboarding-period"
                  value={p}
                  checked={chosenPeriod === p}
                  onChange={() => setPeriod(p)}
                />
                {p}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="flex justify-end gap-2">
          <Button
            type="button"
            variant="ghost"
            onClick={() => submit(true)}
            disabled={save.isPending}
          >
            Skip for now
          </Button>
          <Button type="submit" loading={save.isPending} disabled={chosenMarkets.length === 0}>
            Save preferences
          </Button>
        </div>
      </form>
    </Modal>
  )
}
