import type { Evaluation, Language } from '@/api/types'

const words = {
  english: { verdict: 'Verdict', score: 'Score', of: 'out of 100', good: 'Strengths', improve: 'To improve', wrong: 'False claims', correct: 'Correct', partially_correct: 'Partly correct', incorrect: 'Incorrect' },
  hinglish: { verdict: 'आपका verdict', score: 'Score', of: 'out of 100', good: 'आपकी strengths', improve: 'इन points को improve करें', wrong: 'गलत claims', correct: 'सही', partially_correct: 'आंशिक रूप से सही', incorrect: 'गलत' },
  hindi: { verdict: 'निर्णय', score: 'अंक', of: '100 में से', good: 'आपकी खूबियाँ', improve: 'सुधार करें', wrong: 'गलत दावे', correct: 'सही', partially_correct: 'आंशिक रूप से सही', incorrect: 'गलत' },
}

/** Built only from the evaluation response. Capped at Bulbul's 2500 characters. */
export function spokenVerdict(e: Evaluation, language: Language): string {
  const w = words[language]
  const list = (title: string, items: string[]) => (items.length ? `${title}: ${items.slice(0, 2).join(' ')}` : '')
  return [
    `${w.verdict}: ${w[e.verdict]}. ${w.score}: ${e.score} ${w.of}.`,
    list(w.good, e.strengths),
    list(w.improve, e.improvements),
    list(w.wrong, e.false_claims.map((c) => c.claim)),
    e.overall_feedback,
  ].filter(Boolean).join('\n').slice(0, 2500)
}
