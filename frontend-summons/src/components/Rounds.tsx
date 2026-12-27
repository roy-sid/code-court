import { TOTAL_ROUNDS } from '@/trial/store'

export default function Rounds({ round }: { round: number }) {
  return (
    <div>
      <p className="display text-3xl">Round {round} of {TOTAL_ROUNDS}</p>
      <div className="mt-2 flex gap-2" aria-hidden="true">
        {Array.from({ length: TOTAL_ROUNDS }, (_, i) => (
          <span key={i} className={`h-4 flex-1 border-[3px] border-ink ${i < round ? 'bg-ultra' : 'bg-paper'}`} />
        ))}
      </div>
    </div>
  )
}
