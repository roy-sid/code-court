
import { useContext } from 'react'
import CourtGuide from '@/components/CourtGuide'
import { Nav } from '@/components/nav'
import { trialStore, useTrial } from '@/trial/useTrial'

export default function Masthead() {
  const { trial } = useTrial()
  const nav = useContext(Nav)

  return (
    <header className="grid items-center gap-x-4 border-b-[3px] border-ink px-5 py-3 font-bold md:grid-cols-[1fr_auto_1fr] md:px-8">
      <div className="order-2 flex justify-center md:order-1 md:justify-start">
        <CourtGuide />
      </div>

      <div className="order-1 min-w-0 text-center md:order-2">
        <p className="font-['Times_New_Roman',Times,serif] text-5xl font-bold leading-tight md:text-6xl">
          Code Court
        </p>

        <p className="mt-1 text-lg font-bold italic leading-tight md:text-2xl">
          Your code. Your defence. Your verdict.
        </p>
      </div>

      <div className="order-3 flex min-w-0 flex-wrap items-center justify-center gap-x-4 md:justify-end">
        {trial && (
          <span className="min-w-0 break-all font-mono text-sm font-normal">
            {trial.repo}
          </span>
        )}
        {trial && (
          <button
            type="button"
            className="min-h-11 underline underline-offset-4"
            onClick={trialStore.reset}
          >
            Start over
          </button>
        )}
        {nav && (
          <button
            type="button"
            className="min-h-11 underline underline-offset-4"
            onClick={nav.openFiles}
          >
            Case files
          </button>
        )}
        {nav && (
          <button
            type="button"
            className="min-h-11 underline underline-offset-4"
            onClick={nav.signOut}
          >
            Sign out
          </button>
        )}
      </div>
    </header>
  )
}
