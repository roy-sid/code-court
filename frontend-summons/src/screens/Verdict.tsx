import { useContext } from 'react'
import { Nav } from '@/components/nav'
import Rounds from '@/components/Rounds'
import Spoken from '@/voice/Spoken'
import { spokenVerdict } from '@/voice/spokenVerdict'
import Button from '@/components/Button'
import SourceExhibit from '@/components/SourceExhibit'
import { verdictWords } from '@/lib/copy'
import type { Verdict as VerdictKind } from '@/api/types'
import { TOTAL_ROUNDS } from '@/trial/store'
import { trialStore, useTrial } from '@/trial/useTrial'

const slabTone: Record<VerdictKind, string> = {
  correct: 'bg-ultra text-paper',
  partially_correct: 'bg-paper text-ultra',
  incorrect: 'bg-ink text-paper',
}

export default function Verdict() {
  const { evaluation, question, finished, language, report } = useTrial()
  const nav = useContext(Nav)
  if (!evaluation || !question) return null

  const marked = evaluation.false_claims.flatMap((claim) => claim.source_lines)
  const words = verdictWords[evaluation.verdict]

  return (
    <>
      <div className="overflow-hidden border-b-[3px] border-ink">
        <div className={`slam px-5 py-8 md:px-8 md:py-10 ${slabTone[evaluation.verdict]}`} data-verdict={evaluation.verdict}>
          <p className="text-lg font-bold">
            Round {question.number} of {question.total ?? TOTAL_ROUNDS}
            {finished && ', the final ruling'}
          </p>
          <h1 tabIndex={-1} aria-label={`Verdict: ${words.join(' ')}`} className="display my-3 text-[clamp(4.5rem,18vw,13rem)]">
            {words.map((word) => (
              <span key={word} className="block" aria-hidden="true">{word}</span>
            ))}
          </h1>
          <p className="land font-display text-6xl font-black md:text-7xl">
            {evaluation.score}
            <span className="font-sans text-2xl font-bold"> out of 100</span>
          </p>
        </div>
      </div>

      <div className="space-y-3 p-5 md:p-8">
        <Rounds round={question.number} />
        <p className="text-lg font-bold">
          {finished ? 'The examination is complete. Every round has been judged.' : 'The final result is still pending.'}
        </p>
        <Spoken key={question.question_id} text={spokenVerdict(evaluation, language)} language={language} label="verdict" />
      </div>

      <p className="max-w-[70ch] p-5 text-xl leading-relaxed md:p-8 md:text-2xl">{evaluation.overall_feedback}</p>

      <div className="grid border-y-[3px] border-ink md:grid-cols-2">
        <Findings title="Strengths" items={evaluation.strengths} className="border-b-[3px] border-ink md:border-b-0 md:border-r-[3px]" />
        <Findings title="Improvements" items={evaluation.improvements} />
      </div>

      {evaluation.false_claims.length > 0 && (
        <section className="border-b-[3px] border-ink bg-paper p-5 md:p-8">
          <h2 className="display text-4xl md:text-5xl">
            {evaluation.false_claims.length === 1 ? 'False claim' : 'False claims'}
          </h2>
          <ul>
            {evaluation.false_claims.map((claim, index) => (
              <li key={index} className="mt-5 border-t-[3px] border-ink pt-4 text-lg">
                <p className="break-words font-bold">
                  <span className="strike">{claim.claim}</span>
                </p>
                <p className="mt-2 max-w-[70ch] break-words">{claim.explanation}</p>
                <p className="mt-2 font-mono text-base text-ultra">
                  Source {claim.source_lines.length === 1 ? 'line' : 'lines'} {claim.source_lines.join(', ')}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="space-y-4 p-5 md:p-8">
        <h2 className="display text-4xl md:text-5xl">The evidence</h2>
        <p className="max-w-[70ch] break-words text-lg font-bold">{question.question}</p>
        <SourceExhibit question={question} marked={marked} />
      </section>

      {report && (
        <section className="space-y-3 border-t-8 border-ink bg-paper p-5 md:p-8">
          <h2 className="display text-5xl md:text-7xl">{report.passed ? 'Passed' : 'Failed'}: {report.score}/100</h2>
          <p className="text-xl font-bold">Codebase Mastery Rating {report.mastery}/10, based on {report.round_scores.length} questions</p>
          <p className="text-lg">Round scores: {report.round_scores.join(', ')}. Pass mark: 60.</p>
          {report.study_topics.length > 0 && <Findings title="Study next" items={report.study_topics} />}
        </section>
      )}

      <div className="flex flex-wrap gap-4 border-t-8 border-ink p-5 md:p-8">
        {finished ? (
          <>
            <Button tone="blue" className="!text-3xl" onClick={trialStore.reset}>Return to home</Button>
            <Button className="!text-3xl" onClick={trialStore.reset}>Start new trial</Button>
            {nav && <Button tone="outline" className="!text-3xl" onClick={nav.openFiles}>Case files</Button>}
          </>
        ) : (
          <>
            <Button tone="blue" className="!text-3xl" onClick={trialStore.nextRound}>Next round</Button>
            <Button tone="outline" className="!text-3xl" onClick={trialStore.reset}>Start new trial</Button>
          </>
        )}
      </div>
    </>
  )
}

function Findings({ title, items, className = '' }: { title: string; items: string[]; className?: string }) {
  return (
    <section className={`min-w-0 p-5 md:p-8 ${className}`}>
      <h2 className="display text-4xl md:text-5xl">{title}</h2>
      {items.length === 0 ? (
        <p className="mt-4 text-lg">None recorded.</p>
      ) : (
        <ul className="mt-4">
          {items.map((item, index) => (
            <li key={index} className="rule-draw break-words py-3 text-lg">{item}</li>
          ))}
        </ul>
      )}
    </section>
  )
}
