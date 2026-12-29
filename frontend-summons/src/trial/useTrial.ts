import { useSyncExternalStore } from 'react'
import { createTrialStore } from './store'

export const trialStore = createTrialStore()

export function useTrial() {
  return useSyncExternalStore(trialStore.subscribe, trialStore.getState)
}

void trialStore.restore()
