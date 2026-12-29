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
  const [openId, setOpenId] = useState('')
  const view = (id: string) => { setOpenId(id); window.scrollTo(0, 0) }
  const detail = data?.items.find((c) => c.id === openId)
  if (detail) return <Detail card={detail} onBack={() => view('')} />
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
      {data?.items.map((card, index) => (
        <details key={card.id} open={index === 0} className="mx-auto max-w-[210mm] border-[3px] border-ink bg-paper p-5 md:p-10">
          <summary className="cursor-pointer break-words font-bold">Case {card.id.slice(0, 8).toUpperCase()}: {card.repo}, {card.score}/100</summary>
          <header className="my-4 border-y-[3px] border-ink py-4 text-center font-['Times_New_Roman',Times,serif]">
            <h2 className="text-3xl font-bold">Charge sheet</h2>
            <p className="break-all text-lg">{card.repo}</p>
            <p>Examined {new Date(card.date).toLocaleDateString()}</p>
          </header>
          <p className="display text-5xl">{card.passed ? 'Passed' : 'Failed'}: {card.score}/100</p>
          <p className="font-bold">Mastery rating {card.mastery}/10</p>
          {card.comparison && <p>{card.comparison.comparable ? `Previous score: ${card.comparison.previous_score}` : 'Settings differ from the earlier trial, so scores are not compared.'}</p>}
          <Scores title="Performance" rows={Object.entries({ ...card.by_category, ...card.by_importance })} />
          <Points title="Key strengths" items={card.strengths?.slice(0, 3)} />
          <Points title="Key weaknesses" items={card.weaknesses?.slice(0, 3)} />
          <h3 className="mt-4 border-b-[3px] border-ink text-xl font-bold">Recommended study</h3>
          {card.study_topics.length === 0 && <p>None recorded.</p>}
          {card.study_topics.map((topic) => (
            <label key={topic} className="mt-1 block">
              <input type="checkbox" checked={card.done.includes(topic)}
                onChange={(e) => plan(card.id, { done: e.target.checked ? [...card.done, topic] : card.done.filter((t) => t !== topic) })} /> {topic}
            </label>
          ))}
          <h3 className="mt-4 border-b-[3px] border-ink text-xl font-bold">Retrial</h3>
          <p className="font-bold">Status: {STATUS[card.status] ?? card.status}</p>
          {card.due_at && <p>Deadline: {new Date(card.due_at).toLocaleString()}. Retrial opens then.</p>}
          {card.missed && <p>The deadline was missed. This stays on record.</p>}
          <div className="mt-3 flex flex-wrap gap-3">
            {!card.due_at && ([24, 48] as const).map((hours) => (
              <Button key={hours} tone="outline" onClick={() => plan(card.id, { hours })}>Retest in {hours} hours</Button>
            ))}
            <Button tone="blue" disabled={!!card.due_at && Date.parse(card.due_at) > Date.now()} onClick={() => retrial(card)}>Start retrial</Button>
            <Button onClick={() => view(card.id)}>View detailed examination</Button>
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

const STATUS: Record<string, string> = { Pending: 'Preparation pending', Active: 'Active preparation' }

function Scores({ title, rows }: { title: string; rows: [string, number][] }) {
  return (
    <>
      <h3 className="mt-4 border-b-[3px] border-ink text-xl font-bold">{title}</h3>
      {rows.map(([name, score]) => <p key={name} className="flex justify-between gap-4"><span className="break-all">{name.replace('_', ' ')}</span><span>{score}/100</span></p>)}
    </>
  )
}

function Points({ title, items }: { title: string; items?: string[] }) {
  return (
    <>
      <h3 className="mt-4 border-b-[3px] border-ink text-xl font-bold">{title}</h3>
      {items?.length ? <ul className="list-disc pl-6">{items.map((t, i) => <li key={i}>{t}</li>)}</ul> : <p>None recorded.</p>}
    </>
  )
}

function Detail({ card, onBack }: { card: Card; onBack: () => void }) {
  return (
    <section className="mx-auto max-w-5xl space-y-4 p-5 md:p-8">
      <Button tone="outline" onClick={onBack}>Back to charge sheet</Button>
      <h1 className="display text-5xl">Detailed examination</h1>
      <p className="break-all font-bold">{card.repo}, {card.score}/100</p>
      <Scores title="By function" rows={(card.topics ?? []).map((t) => [t.topic, t.score])} />
      <Points title="All strengths" items={card.strengths} />
      <Points title="All weaknesses" items={card.weaknesses} />
      {card.comparison?.concepts?.map((c) => <p key={c.concept}>{c.status}: {c.concept}</p>)}
      {card.questions.map((q, i) => (
        <article key={i} className="min-w-0 border-[3px] border-ink bg-paper p-4">
          <h2 className="text-xl font-bold">{i + 1}. {q.question}</h2>
          <p className="font-bold">{q.evaluation.score}/100{q.evaluation.verdict && `, ${q.evaluation.verdict.replace('_', ' ')}`}</p>
          <p className="my-2 border-l-8 border-ultra pl-3">Your answer: {q.answer}</p>
          <p>{q.evaluation.overall_feedback}</p>
          {q.evaluation.strengths.map((t) => <p key={t}>Strength: {t}</p>)}
          {q.evaluation.improvements.map((t) => <p key={t}>Improve: {t}</p>)}
          {q.evaluation.false_claims.map((c) => <p key={c.claim}>False claim: {c.claim} {c.explanation}</p>)}
          <p className="mt-2 font-bold">Reference points</p>
          <ul className="list-disc pl-6">
            {q.reference_points.map((p) => <li key={p.text}>{p.text} (lines {p.lines.join(', ')}){p.why && `. Why it matters: ${p.why}`}{p.accept && `. Also accepted: ${p.accept}`}</li>)}
          </ul>
          <pre className="mt-2 overflow-x-auto text-sm">{`${q.file} from line ${q.start_line}\n${q.source}`}</pre>
        </article>
      ))}
    </section>
  )
}
