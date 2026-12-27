import { useEffect, useState } from 'react'

/** Honest progress: a moving bar and elapsed time, no invented percentage. */
export default function Waiting({ label }: { label: string }) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(timer)
  }, [])

  return (
    <div className="border-[3px] border-ink bg-paper">
      <div className="waiting-bar h-5 border-b-[3px] border-ink" aria-hidden="true" />
      <div className="flex flex-wrap items-baseline justify-between gap-3 p-4">
        <p role="status" className="text-lg font-bold">{label}</p>
        <p className="font-mono text-sm" aria-hidden="true">{seconds}s</p>
      </div>
      {seconds >= 20 && <p className="px-4 pb-4">The model can take a minute or more. Keep this page open.</p>}
    </div>
  )
}
