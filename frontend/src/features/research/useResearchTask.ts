import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import {
  eventsUrl,
  getEventsToken,
  getResearchDetail,
  researchTaskKey,
  TERMINAL_STATUSES,
  type ResearchTaskDetail,
} from '@/api/research'
import type { ResearchProgress, ResearchStatus } from '@/types/api'

const POLL_MS = 2000

/**
 * The task detail, kept live while it runs: Server-Sent Events when the browser supports
 * them (auth via a short-lived, task-bound token), otherwise polling every 2 s.
 */
export function useResearchTask(taskId: string) {
  const queryClient = useQueryClient()
  const [streaming, setStreaming] = useState(false)
  const query = useQuery({
    queryKey: researchTaskKey(taskId),
    queryFn: () => getResearchDetail(taskId),
    retry: false,
    refetchInterval: (q) => {
      const status = q.state.data?.status
      if (!status || TERMINAL_STATUSES.has(status) || streaming) return false
      return POLL_MS
    },
  })
  const status = query.data?.status
  const running = status !== undefined && !TERMINAL_STATUSES.has(status)

  useEffect(() => {
    if (!running || typeof EventSource === 'undefined') return
    let source: EventSource | null = null
    let cancelled = false
    const key = researchTaskKey(taskId)
    const finish = () => {
      source?.close()
      setStreaming(false)
      void queryClient.invalidateQueries({ queryKey: key })
      void queryClient.invalidateQueries({ queryKey: ['research'] })
    }

    void getEventsToken(taskId)
      .then(({ token }) => {
        if (cancelled) return
        source = new EventSource(eventsUrl(taskId, token))
        setStreaming(true)
        source.addEventListener('progress', (e) => {
          const data = JSON.parse((e as MessageEvent<string>).data) as {
            status: ResearchStatus
            progress: ResearchProgress
          }
          queryClient.setQueryData<ResearchTaskDetail>(key, (old) =>
            old ? { ...old, status: data.status, progress: data.progress } : old,
          )
          // A terminal status flips `running`, and this effect's cleanup closes the stream
          // before the `done` event can arrive: fetch the full result (summary, coverage,
          // findings) now, or the page would show "Completed" with no results.
          if (TERMINAL_STATUSES.has(data.status)) finish()
        })
        source.addEventListener('done', finish)
        source.onerror = () => {
          // Fall back to polling; the token is short-lived, so do not reconnect with it.
          source?.close()
          setStreaming(false)
        }
      })
      .catch(() => setStreaming(false))

    return () => {
      cancelled = true
      source?.close()
      setStreaming(false)
    }
  }, [running, taskId, queryClient])

  return { ...query, streaming }
}
