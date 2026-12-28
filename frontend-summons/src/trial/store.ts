// All trial state and every request live here, outside React, so there is one
// source of truth and no stale closures. Components only read and call actions.

import { api, ApiError } from '@/api/client'
import type { Evaluation, Language, TrialQuestion } from '@/api/types'

export const TOTAL_ROUNDS = 3 // MAX_ROUNDS in the backend
// About 90 s in total: the backend's longest operation deadline.
const BUSY_RETRY_DELAYS = [1000, 2000, 4000, 8000, 16000, 30000, 30000]
export const MAX_ANSWER_LENGTH = 4000 // MAX_ANSWER_LENGTH in the backend
// The backend stored the answer before failing, so only that text is accepted now.
const ANSWER_ON_RECORD = ['EVALUATION_FAILED', 'SARVAM_UNAVAILABLE', 'SARVAM_MISCONFIGURED', 'COURT_TIMEOUT']

export type Operation = 'create' | 'question' | 'answer'

export interface TrialState {
  screen: 'landing' | 'courtroom' | 'verdict'
  language: Language
  trial: { id: string; repo: string } | null
  question: TrialQuestion | null
  evaluation: Evaluation | null
  finished: boolean
  pending: Operation | null
  error: { op: Operation; code: string; message: string; retryable: boolean } | null
  /** What is in the answer box. The app never rewrites it. */
  draft: string
  /** Set once the backend has committed an answer: only this exact text is accepted. */
  lockedAnswer: string | null
  /** First answer whose outcome is unknown (lost connection), in case the server kept it. */
  unconfirmedAnswer: string | null
}

const initialState: TrialState = {
  screen: 'landing',
  language: 'hinglish',
  trial: null,
  question: null,
  evaluation: null,
  finished: false,
  pending: null,
  error: null,
  draft: '',
  lockedAnswer: null,
  unconfirmedAnswer: null,
}

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

export function createTrialStore() {
  let state = initialState
  // Bumped on reset. Responses from an abandoned trial are ignored.
  let session = 0
  let lastRepoUrl = ''
  const listeners = new Set<() => void>()

  function set(patch: Partial<TrialState>) {
    state = { ...state, ...patch }
    listeners.forEach((listener) => listener())
  }

  /** Runs one request at a time, retrying BUSY with backoff. */
  async function run<T>(op: Operation, request: () => Promise<T>, onSuccess: (value: T) => void) {
    if (state.pending) return
    const mine = session
    set({ pending: op, error: null })

    for (let attempt = 0; ; attempt += 1) {
      try {
        const value = await request()
        if (mine !== session) return
        set({ pending: null })
        onSuccess(value)
        return
      } catch (cause) {
        if (mine !== session) return
        const error =
          cause instanceof ApiError
            ? cause
            : new ApiError('UNKNOWN', 'Something went wrong in the browser.', false, 0)
        const delay = BUSY_RETRY_DELAYS[attempt]
        if (error.code === 'BUSY' && delay !== undefined) {
          await sleep(delay)
          if (mine !== session) return
          continue
        }
        set({
          pending: null,
          error: { op, code: error.code, message: error.message, retryable: error.retryable },
        })
        if (op === 'answer') recordFailedAnswer(error)
        return
      }
    }
  }

  let sentAnswer = ''
  function recordFailedAnswer(error: ApiError) {
    if (ANSWER_ON_RECORD.includes(error.code)) {
      set({ lockedAnswer: sentAnswer, draft: sentAnswer })
    } else if (['NETWORK', 'UNEXPECTED_RESPONSE', 'BUSY'].includes(error.code)) {
      set({ unconfirmedAnswer: state.unconfirmedAnswer ?? sentAnswer })
    }
  }

  function fetchQuestion() {
    const { trial } = state
    if (!trial) return Promise.resolve()
    return run('question', () => api.nextQuestion(trial.id), (question) => {
      // The server repeats an unanswered question: keep what was typed for it.
      if (question.question_id === state.question?.question_id) return set({ question })
      set({
        screen: 'courtroom',
        question,
        evaluation: null,
        draft: '',
        lockedAnswer: null,
        unconfirmedAnswer: null,
      })
    })
  }

  function createTrial(repoUrl: string) {
    lastRepoUrl = repoUrl
    return run('create', () => api.createTrial({ repo_url: repoUrl, language: state.language }), (response) => {
      set({ screen: 'courtroom', trial: { id: response.trial_id, repo: response.repo } })
      void fetchQuestion()
    })
  }

  function submit(text: string) {
    const { trial, question, evaluation } = state
    const answer = text.trim()
    if (state.pending || !trial || !question || evaluation || !answer) return Promise.resolve()
    sentAnswer = answer
    return run(
      'answer',
      () => api.submitAnswer(trial.id, { question_id: question.question_id, answer }),
      (response) => {
        set({
          screen: 'verdict',
          evaluation: response.evaluation,
          finished: response.trial_finished,
          lockedAnswer: null,
          unconfirmedAnswer: null,
        })
      },
    )
  }

  return {
    getState: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    createTrial,
    setLanguage(language: Language) {
      if (!state.trial && !state.pending) set({ language })
    },
    fetchQuestion,
    setDraft(draft: string) {
      if (!state.lockedAnswer && state.pending !== 'answer') set({ draft })
    },
    submitAnswer: () => submit(state.lockedAnswer ?? state.draft),
    resendUnconfirmed: () => submit(state.unconfirmedAnswer ?? ''),
    nextRound() {
      if (state.pending || !state.evaluation || state.finished) return
      set({ screen: 'courtroom', question: null, evaluation: null, draft: '', error: null })
      void fetchQuestion()
    },
    retry() {
      const op = state.error?.op
      if (op === 'create') void createTrial(lastRepoUrl)
      if (op === 'question') void fetchQuestion()
      // Resend exactly what was sent, so a committed verdict can be recovered.
      if (op === 'answer') void submit(state.lockedAnswer ?? sentAnswer)
    },
    dismissError: () => set({ error: null }),
    reset() {
      session += 1
      state = { ...initialState, language: state.language }
      listeners.forEach((listener) => listener())
    },
  }
}

export type TrialStore = ReturnType<typeof createTrialStore>
