import { TOTAL_ROUNDS } from '@/trial/store'
import { useTrial } from '@/trial/useTrial'

export default function Rounds({ round }: { round: number }) {
  const total = useTrial().question?.total ?? TOTAL_ROUNDS
  return (
    <div>
      <p className="display text-3xl">Round {round} of {total}</p>
      <div className="mt-2 flex gap-2" aria-hidden="true">
        {Array.from({ length: total }, (_, i) => (
          <span key={i} className={`h-4 flex-1 border-[3px] border-ink ${i < round ? 'bg-ultra' : 'bg-paper'}`} />
        ))}
      </div>
    </div>
  )
}
