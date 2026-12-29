import { examConfig } from '@/lib/examConfig'
// All trial state and every request live here, outside React, so there is one
// source of truth and no stale closures. Components only read and call actions.

import { api, ApiError } from '@/api/client'
import type { SubmitAnswerResponse } from '@/api/types'
import type { Evaluation, Language, TrialQuestion } from '@/api/types'

export const TOTAL_ROUNDS = 3 // MAX_ROUNDS in the backend
// About 90 s in total: the backend's longest operation deadline.
const BUSY_RETRY_DELAYS = [1000, 2000, 4000, 8000, 16000, 30000, 30000]
export const MAX_ANSWER_LENGTH = 4000 // MAX_ANSWER_LENGTH in the backend
// The backend stored the answer before failing, so only that text is accepted now.
const ANSWER_ON_RECORD = [
  'EVALUATION_FAILED', 'EVALUATION_CALL_LIMIT', 'EVALUATION_BUDGET_EXHAUSTED',
  'SARVAM_UNAVAILABLE', 'SARVAM_MISCONFIGURED', 'COURT_TIMEOUT',
]

export type Operation = 'create' | 'question' | 'answer'

export interface TrialState {
  screen: 'landing' | 'courtroom' | 'verdict'
  language: Language
  trial: { id: string; repo: string } | null
  question: TrialQuestion | null
  evaluation: Evaluation | null
  finished: boolean
  progress?: string
  report?: SubmitAnswerResponse['report']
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
  progress: '',
  report: null,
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
  let preparingId = ''
  const listeners = new Set<() => void>()

  const KEY = 'cc-trial'
  const remember = (id: string) => {
    try { id ? localStorage.setItem(KEY, id) : localStorage.removeItem(KEY) } catch { /* storage blocked */ }
  }

  /** Reads server state after a refresh. Submits nothing. */
  async function restore(): Promise<void> {
    let id = ''
    try { id = localStorage.getItem(KEY) ?? '' } catch { return }
    if (!id || state.trial || state.pending) return
    const mine = session
    try {
      let saved = await api.trialState(id)
      while (saved.stage === 'busy' && mine === session) {
        if (saved.answer && !saved.response) {
          set({ trial: { id, repo: saved.repo }, screen: 'courtroom', question: saved.question,
            draft: saved.answer, lockedAnswer: saved.answer, pending: 'answer' })
        }
        await sleep(2000)
        saved = await api.trialState(id)
      }
      if (mine !== session) return
      set({ pending: null })
      const trial = { id, repo: saved.repo }
      const { question, response } = saved
      if (question && response) {
        set({ trial, language: saved.language, screen: 'verdict', question, evaluation: response.evaluation,
          finished: response.trial_finished, report: response.report })
      } else {
        set({ trial, language: saved.language, screen: 'courtroom', question, draft: saved.answer ?? '', lockedAnswer: saved.answer })
        if (!question) void fetchQuestion()
      }
    } catch (error) {
      if ((error as { status?: number }).status === 404) remember('')
    }
  }

  function set(patch: Partial<TrialState>) {
    if (patch.trial) remember(patch.trial.id)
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

  function createTrial(repoUrl: string, retrialOf?: string) {
    lastRepoUrl = repoUrl
    return run('create', () => api.createTrial({ ...examConfig, retrial_of: retrialOf, repo_url: repoUrl, language: state.language }).then(async (created) => {
      const mine = session
      preparingId = created.trial_id
      try {
        for (let ready = false; !ready && mine === session; ) {
          const step = await api.prepare(created.trial_id)
          ready = step.ready
          set({ progress: `${step.prepared} of ${step.total} questions prepared (${step.stage ?? 'generating'})` })
        }
      } catch {
        // The question request resumes preparation and reports any failure.
      }
      preparingId = ''
      return created
    }), (response) => {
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
          report: response.report,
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
    restore,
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
      remember('')
      // Stop preparation on the server too; a started examination refuses this.
      const unstarted = preparingId || (state.trial && !state.question ? state.trial.id : '')
      if (unstarted) void api.cancel?.(unstarted)?.catch(() => undefined)
      preparingId = ''
      session += 1
      state = { ...initialState, language: state.language }
      listeners.forEach((listener) => listener())
    },
  }
}

export type TrialStore = ReturnType<typeof createTrialStore>
