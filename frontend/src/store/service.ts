import { create } from 'zustand'

/** Why the backend cannot answer right now; null while everything works. */
export type ServiceProblem = 'unreachable' | 'database' | null

interface ServiceState {
  problem: ServiceProblem
  setProblem: (problem: ServiceProblem) => void
}

export const useServiceStore = create<ServiceState>()((set) => ({
  problem: null,
  setProblem: (problem) => set({ problem }),
}))

/** Called by the API client after every request. */
export function reportService(problem: ServiceProblem): void {
  if (useServiceStore.getState().problem !== problem) useServiceStore.getState().setProblem(problem)
}
