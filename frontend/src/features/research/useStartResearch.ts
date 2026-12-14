import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { startResearch } from '@/api/research'
import { toast } from '@/store/toast'
import type { AnalysisPeriod } from '@/types/api'

export function useStartResearch() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      period,
      ...v
    }: {
      exchange: string
      symbol: string
      period?: AnalysisPeriod | undefined
    }) => startResearch(period ? { ...v, period } : v),
    onSuccess: (res, v) => {
      if (res.existing)
        toast.info(`A research run for ${v.symbol.toUpperCase()} is already in progress.`)
      void queryClient.invalidateQueries({ queryKey: ['research'] })
      navigate(`/research/${res.task_id}`)
    },
    onError: (e) =>
      toast.error(e instanceof ApiError ? e.message : 'Could not start the research run.'),
  })
}
