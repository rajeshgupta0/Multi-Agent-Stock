import { Button } from '@/components/ui/Button'
import type { AnalysisPeriod } from '@/types/api'

import { useStartResearch } from './useStartResearch'

export function StartResearchButton({
  exchange,
  symbol,
  period,
  variant = 'primary',
  className,
  label,
}: {
  exchange: string
  symbol: string
  period?: AnalysisPeriod
  variant?: 'primary' | 'secondary'
  className?: string
  /** Short visible label; the accessible name always says what it starts. */
  label?: string
}) {
  const start = useStartResearch()
  return (
    <Button
      variant={variant}
      className={className}
      loading={start.isPending}
      onClick={() => start.mutate({ exchange, symbol, period })}
      {...(label ? { 'aria-label': `Start full research for ${symbol}` } : {})}
    >
      {label ?? 'Start full research'}
    </Button>
  )
}
