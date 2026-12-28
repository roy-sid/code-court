import { trialStore } from '@/trial/useTrial'
import Button from './Button'

/** Leaves a pending request. The server may still finish it; the reply is ignored. */
export default function StartOver() {
  return (
    <div className="space-y-2">
      <Button tone="outline" onClick={trialStore.reset}>Start over</Button>
      <p className="text-sm">This leaves the trial. A request already sent may still finish on the server.</p>
    </div>
  )
}
