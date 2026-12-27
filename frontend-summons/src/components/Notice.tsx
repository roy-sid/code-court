import type { ReactNode } from 'react'
import { errorCopy } from '@/lib/copy'
import { trialStore, useTrial } from '@/trial/useTrial'
import Button from './Button'

/** The only place errors are shown. Each screen renders it once. */
export default function Notice({ children }: { children?: ReactNode }) {
  const { error, question } = useTrial()
  if (!error) return null
  const { headline, detail } = errorCopy(error)
  // An error with no question must stay: it carries the only way forward.
  const dismissible = error.op !== 'question' || question !== null

  return (
    <div role="alert" className="notice border-[3px] border-ink bg-paper text-ink">
      <p className="bg-ink px-4 py-2 font-display text-2xl font-black uppercase text-paper">{headline}</p>
      <div className="space-y-3 p-4">
        {detail && <p className="max-w-prose break-words">{detail}</p>}
        <div className="flex flex-wrap gap-3">
          {error.retryable && <Button tone="blue" onClick={trialStore.retry}>Try again</Button>}
          {children}
          {dismissible && <Button tone="outline" onClick={trialStore.dismissError}>Dismiss</Button>}
        </div>
      </div>
    </div>
  )
}
