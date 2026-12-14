import { useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useState } from 'react'

import { ApiError } from '@/api/client'
import { toast } from '@/store/toast'

/** Calls the endpoint with refresh=true and puts the result into the query cache. */
export function useRefresh<T>(queryKey: QueryKey, fetcher: () => Promise<T>) {
  const queryClient = useQueryClient()
  const [refreshing, setRefreshing] = useState(false)
  const refresh = async () => {
    setRefreshing(true)
    try {
      queryClient.setQueryData(queryKey, await fetcher())
      toast.success('Data refreshed')
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : 'Could not refresh the data')
    } finally {
      setRefreshing(false)
    }
  }
  return { refresh, refreshing }
}
