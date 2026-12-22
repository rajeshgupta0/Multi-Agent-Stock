import { useMutation, useQueryClient } from '@tanstack/react-query'

import { regenerateReport, reportsKey } from '@/api/reports'
import { serverErrorMessage } from '@/lib/errors'
import { toast } from '@/store/toast'

export function useRegenerateReport(taskId: string, onDone?: (reportId: string) => void) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => regenerateReport(taskId),
    onSuccess: (res) => {
      toast.success(`Report version ${res.version} is ready`)
      onDone?.(res.report_id)
    },
    onError: (e) => toast.error(serverErrorMessage(e, 'The report could not be generated.')),
    onSettled: () =>
      Promise.all(
        [reportsKey, ['research'], ['research-task', taskId], ['research-status', taskId]].map(
          (queryKey) => queryClient.invalidateQueries({ queryKey }),
        ),
      ),
  })
}
