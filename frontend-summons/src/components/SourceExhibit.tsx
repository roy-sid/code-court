import type { TrialQuestion } from '@/api/types'

export default function SourceExhibit({
  question,
  marked = [],
}: {
  question: TrialQuestion
  marked?: number[]
}) {
  const lines = question.source.replace(/\n$/, '').split('\n')
  const name = `${question.function} in ${question.file}`

  return (
    <figure className="min-w-0 border-[3px] border-ink bg-ink text-paper">
      <figcaption className="flex flex-wrap justify-between gap-2 bg-paper px-4 py-2 text-ink">
        <span className="min-w-0 break-all font-bold">
          {question.file}, {question.function}
        </span>
        <span>
          Lines {question.start_line} to {question.end_line}
        </span>
      </figcaption>
      <div className="max-h-[60vh] overflow-auto py-3" tabIndex={0} role="region" aria-label={`Source of ${name}`}>
        <pre className="w-max min-w-full font-mono text-[15px] leading-7">
          {lines.map((line, index) => {
            const number = question.start_line + index
            const isMarked = marked.includes(number)
            return (
              <code key={number} className={`flex pr-6 ${isMarked ? 'bg-ultra' : 'bg-ink'}`} data-marked={isMarked || undefined}>
                <span className="sticky left-0 w-16 shrink-0 select-none bg-inherit pr-4 text-right text-concrete">
                  {isMarked && <span className="sr-only">Disputed line </span>}
                  {number}
                </span>
                <span className="whitespace-pre">{line || ' '}</span>
              </code>
            )
          })}
        </pre>
      </div>
    </figure>
  )
}
