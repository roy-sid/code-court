import { trialStore, useTrial } from '@/trial/useTrial'

export default function Masthead() {
  const { trial } = useTrial()
  return (
    <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b-[3px] border-ink px-5 py-3 font-bold md:px-8">
      <span>Code Court</span>
      {trial ? (
        <div className="flex min-w-0 flex-wrap items-center gap-x-5 gap-y-2">
          <span className="min-w-0 break-all font-mono text-sm font-normal">{trial.repo}</span>
          <button type="button" className="min-h-11 underline underline-offset-4 hover:bg-ink hover:text-paper" onClick={trialStore.reset}>
            Start over
          </button>
        </div>
      ) : (
        <span>Your code. Your defence. Your verdict.</span>
      )}
    </header>
  )
}
