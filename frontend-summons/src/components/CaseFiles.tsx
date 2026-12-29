import { useCallback, useEffect, useState } from 'react'
import { api } from '@/api/client'
import type { Card, History } from '@/api/types'
import Button from '@/components/Button'
import { trialStore } from '@/trial/useTrial'

export default function CaseFiles({ onClose }: { onClose: () => void }) {
  const [data, setData] = useState<History | null>(null)
  const [page, setPage] = useState(1)
  const [error, setError] = useState('')
  const load = useCallback(() => {
    api.history(page).then(setData, () => setError('Could not load your case files.'))
  }, [page])
  useEffect(load, [load])

  const plan = (id: string, body: Parameters<typeof api.updatePlan>[1]) =>
    api.updatePlan(id, body).then(load, () => setError('Could not save.'))

  function retrial(card: Card) {
    trialStore.reset()
    void trialStore.createTrial(`https://github.com/${card.repo}`, card.id)
    onClose()
  }

  const s = data?.stats
  return (
    <section className="space-y-4 p-5 md:p-8">
      <Button tone="outline" onClick={onClose}>Back</Button>
      <h1 className="display text-6xl">YOUR CASE FILES</h1>
      <p className="text-xl">Your engineering journey, one trial at a time.</p>
      {error && <p role="alert">{error}</p>}
      {s && s.total === 0 && <p>No completed examinations yet.</p>}
      {s && s.total > 0 && (
        <p className="font-bold">Total {s.total} · Passed {s.passed} · Failed {s.failed} · Average {s.average} · Latest {s.latest} · Mastery {s.mastery}/10</p>
      )}
      {data?.items.map((card) => (
        <details key={card.id} className="border-[3px] border-ink p-4">
          <summary className="font-bold">{card.repo}, {new Date(card.date).toLocaleDateString()}: {card.score}/100, {card.passed ? 'passed' : 'failed'} ({card.status})</summary>
          {card.comparison && (
            <p>{card.comparison.comparable ? `Previous score: ${card.comparison.previous_score}` : 'Settings differ from the earlier trial, so scores are not compared.'}</p>
          )}
          {Object.entries({ ...card.by_category, ...card.by_importance }).map(([name, score]) => (
            <p key={name}>{name.replace('_', ' ')}: {score}/100</p>
          ))}
          {card.topics?.map((t) => <p key={t.topic}>{t.topic}: {t.score}/100</p>)}
          {card.strengths?.length ? <p>Strengths: {card.strengths.join(' ')}</p> : null}
          {card.weaknesses?.length ? <p>Weaknesses: {card.weaknesses.join(' ')}</p> : null}
          {card.comparison?.concepts?.map((c) => <p key={c.concept}>{c.status}: {c.concept}</p>)}
          {card.questions.map((q, i) => (
            <div key={i} className="mt-3 border-t-[3px] border-ink pt-2">
              <p className="font-bold">{q.question} ({q.evaluation.score}/100)</p>
              <p>Your answer: {q.answer}</p>
              <p>{q.evaluation.overall_feedback}</p>
              {q.evaluation.strengths.map((t) => <p key={t}>Strength: {t}</p>)}
              {q.evaluation.improvements.map((t) => <p key={t}>Improve: {t}</p>)}
              {q.evaluation.false_claims.map((c) => <p key={c.claim}>False claim: {c.claim}. {c.explanation}</p>)}
              <p className="mt-2 font-bold">Reference points</p>
              <ul className="list-disc pl-6">
                {q.reference_points.map((p) => <li key={p.text}>{p.text} (lines {p.lines.join(', ')}){p.why && `. Why it matters: ${p.why}`}{p.accept && `. Also accepted: ${p.accept}`}</li>)}
              </ul>
              <pre className="mt-2 overflow-x-auto text-sm">{`${q.file} from line ${q.start_line}\n${q.source}`}</pre>
            </div>
          ))}
          <h2 className="display mt-4 text-3xl">Study plan</h2>
          {card.study_topics.map((topic) => (
            <label key={topic} className="block">
              <input type="checkbox" checked={card.done.includes(topic)}
                onChange={(e) => plan(card.id, { done: e.target.checked ? [...card.done, topic] : card.done.filter((t) => t !== topic) })} /> {topic}
            </label>
          ))}
          <div className="mt-3 flex flex-wrap gap-3">
            {card.due_at ? <p>Retest due {new Date(card.due_at).toLocaleString()}</p> : ([24, 48] as const).map((hours) => (
              <Button key={hours} tone="outline" onClick={() => plan(card.id, { hours })}>Retest in {hours} hours</Button>
            ))}
            <Button tone="blue" onClick={() => retrial(card)}>Start retrial</Button>
          </div>
        </details>
      ))}
      {data && data.pages > 1 && (
        <p>
          <button disabled={page === 1} onClick={() => setPage(page - 1)}>Newer</button> {page} / {data.pages}{' '}
          <button disabled={page === data.pages} onClick={() => setPage(page + 1)}>Older</button>
        </p>
      )}
    </section>
  )
}
