import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import {
  eventsUrl,
  getEventsToken,
  getResearchDetail,
  getResearchStatus,
  researchStatusKey,
  researchTaskKey,
  TERMINAL_STATUSES,
} from '@/api/research'
import type { TaskStatus } from '@/types/api'

const POLL_MS = 2000

/**
 * A task and its live status. The status arrives as Server-Sent Events when the browser
 * supports them (auth via a short-lived, task-bound token), otherwise by polling /status every
 * 2 s; both carry the same object. The task itself is loaded again once the run is final.
 */
export function useResearchTask(taskId: string) {
  const queryClient = useQueryClient()
  const [streaming, setStreaming] = useState(false)
  const task = useQuery({
    queryKey: researchTaskKey(taskId),
    queryFn: () => getResearchDetail(taskId),
    retry: false,
  })
  const status = useQuery({
    queryKey: researchStatusKey(taskId),
    queryFn: () => getResearchStatus(taskId),
    enabled: task.isSuccess,
    refetchInterval: (q) => {
      const overall = q.state.data?.overall_status
      return streaming || (overall && TERMINAL_STATUSES.has(overall)) ? false : POLL_MS
    },
  })
  const overall = status.data?.overall_status
  const running = overall !== undefined && !TERMINAL_STATUSES.has(overall)
  const taskIsOlder =
    overall !== undefined &&
    TERMINAL_STATUSES.has(overall) &&
    task.data !== undefined &&
    !TERMINAL_STATUSES.has(task.data.status)

  useEffect(() => {
    if (!taskIsOlder) return
    void queryClient.invalidateQueries({ queryKey: researchTaskKey(taskId) })
    void queryClient.invalidateQueries({ queryKey: ['research'] })
  }, [taskIsOlder, taskId, queryClient])

  useEffect(() => {
    if (!running || typeof EventSource === 'undefined') return
    let source: EventSource | null = null
    let cancelled = false
    // Back to polling, which also picks up the final status if the stream ended early.
    const stop = () => {
      source?.close()
      if (!cancelled) setStreaming(false)
    }

    getEventsToken(taskId)
      .then(({ token }) => {
        if (cancelled) return
        source = new EventSource(eventsUrl(taskId, token))
        setStreaming(true)
        source.addEventListener('status', (e) => {
          queryClient.setQueryData(
            researchStatusKey(taskId),
            JSON.parse((e as MessageEvent<string>).data) as TaskStatus,
          )
        })
        source.addEventListener('done', stop)
        source.onerror = stop // the token is short-lived, so do not reconnect with it
      })
      .catch(stop)

    return () => {
      cancelled = true
      source?.close()
      setStreaming(false)
    }
  }, [running, taskId, queryClient])

  return { task, status: status.data }
}
