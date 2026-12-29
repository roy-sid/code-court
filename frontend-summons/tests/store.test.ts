// Store tests on Node's built-in runner (npm test), so no test library is needed.
// @ts-ignore: Node types are not installed
import assert from 'node:assert/strict'
// @ts-ignore
import { afterEach, beforeEach, mock, test } from 'node:test'
import { api, ApiError } from '@/api/client'
import type { SubmitAnswerResponse, TrialQuestion } from '@/api/types'
import { createTrialStore } from '@/trial/store'

const real = { ...api }
let next: () => Promise<TrialQuestion>
let submit: () => Promise<SubmitAnswerResponse>
let sent: unknown[] = []
let asked = 0

const question = (n: number): TrialQuestion => ({
  question_id: `q${n}`, number: n, question: 'What happens?', category: 'edge_case',
  difficulty: 'easy', file: 'a.py', function: `f${n}`, start_line: 1, end_line: 2, source: 'def f():\n    pass',
})
const verdict = (n: number): SubmitAnswerResponse => ({
  question_id: `q${n}`, answer_received: true, evaluation_status: 'completed', round_number: n,
  trial_finished: n === 3,
  evaluation: { score: 100, verdict: 'correct', strengths: [], improvements: [], false_claims: [], overall_feedback: 'ok' },
})
const fail = (code: string) => () => Promise.reject(new ApiError(code, 'x', true, 0))
const queue = <T>(...steps: (() => Promise<T>)[]) => () => (steps.length > 1 ? steps.shift()! : steps[0]!)()
const settle = async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve() }
async function advance(seconds: number) {
  for (let i = 0; i < seconds; i += 1) { mock.timers.tick(1000); await settle() }
}
async function atQuestion() {
  const store = createTrialStore()
  await store.createTrial('https://github.com/o/r')
  await settle()
  return store
}

beforeEach(() => {
  mock.timers.enable({ apis: ['setTimeout'] })
  sent = []
  asked = 0
  next = () => Promise.resolve(question(1))
  submit = () => Promise.resolve(verdict(1))
  api.createTrial = () => Promise.resolve({ trial_id: 't', repo: 'o/r', candidate_count: 4 })
  api.nextQuestion = () => { asked += 1; return next() }
  api.submitAnswer = (_id, body) => { sent.push(body); return submit() }
})
afterEach(() => {
  mock.timers.reset()
  Object.assign(api, real)
})

test('BUSY is retried long enough for the longest backend operation', async () => {
  next = queue(...Array.from({ length: 7 }, () => fail('BUSY')), () => Promise.resolve(question(1)))
  const store = await atQuestion()
  await advance(95)
  assert.equal(asked, 8)
  assert.equal(store.getState().question?.question_id, 'q1')
})

test('BUSY retries are bounded', async () => {
  next = fail('BUSY')
  const store = await atQuestion()
  await advance(200)
  assert.equal(asked, 8)
  assert.equal(store.getState().error?.code, 'BUSY')
})

test('after a network failure Try again resends the same question and answer', async () => {
  submit = queue(fail('NETWORK'), () => Promise.resolve(verdict(1)))
  const store = await atQuestion()
  store.setDraft('my answer')
  await store.submitAnswer()
  assert.equal(store.getState().draft, 'my answer')
  assert.equal(store.getState().unconfirmedAnswer, 'my answer')
  store.setDraft('edited afterwards')
  store.retry()
  await settle()
  assert.deepEqual(sent[1], { question_id: 'q1', answer: 'my answer' })
  assert.equal(store.getState().screen, 'verdict')
})

for (const code of [
  'EVALUATION_FAILED', 'EVALUATION_CALL_LIMIT', 'EVALUATION_BUDGET_EXHAUSTED',
  'SARVAM_UNAVAILABLE', 'COURT_TIMEOUT', 'SARVAM_MISCONFIGURED',
]) {
  test(`the recorded answer is locked after ${code}`, async () => {
    submit = fail(code)
    const store = await atQuestion()
    store.setDraft('mine')
    await store.submitAnswer()
    store.setDraft('other')
    assert.equal(store.getState().lockedAnswer, 'mine')
    assert.equal(store.getState().draft, 'mine')
  })
}

test('the draft is kept when the server repeats the same question', async () => {
  const store = await atQuestion()
  store.setDraft('half written')
  await store.fetchQuestion()
  assert.equal(store.getState().draft, 'half written')
})

test('reset works while pending and the late response is ignored', async () => {
  let arrive!: (q: TrialQuestion) => void
  next = () => new Promise((resolve) => { arrive = resolve })
  const store = await atQuestion()
  assert.equal(store.getState().pending, 'question')
  await store.fetchQuestion() // a second click sends nothing
  assert.equal(asked, 1)
  store.reset()
  arrive(question(1))
  await settle()
  const state = store.getState()
  assert.deepEqual([state.screen, state.question, state.pending, state.trial], ['landing', null, null, null])
})

test('three rounds reach the final verdict', async () => {
  next = queue(...[1, 2, 3].map((n) => () => Promise.resolve(question(n))))
  submit = queue(...[1, 2, 3].map((n) => () => Promise.resolve(verdict(n))))
  const store = await atQuestion()
  for (const n of [1, 2, 3]) {
    assert.equal(store.getState().question?.number, n)
    store.setDraft(`answer ${n}`)
    await store.submitAnswer()
    store.nextRound()
    await settle()
  }
  assert.equal(store.getState().finished, true)
  assert.equal(store.getState().screen, 'verdict')
  assert.equal(asked, 3)
})
