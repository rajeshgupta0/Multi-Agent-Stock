import { api } from './client'

export interface HealthResponse {
  status: 'ok' | 'degraded'
  db: 'ok' | 'down'
  version: string
}

export const getHealth = (): Promise<HealthResponse> => api.get<HealthResponse>('/health')
