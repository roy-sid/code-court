import type {
  TrialSnapshot,
  History,
  CreateTrialRequest,
  Language,
  CreateTrialResponse,
  SubmitAnswerRequest,
  SubmitAnswerResponse,
  TrialQuestion,
} from './types'

const BASE = '/api/v1'
const TOKEN = 'cc-token'

export const session = {
  get: (): string => {
    try { return localStorage.getItem(TOKEN) ?? '' } catch { return '' }
  },
  set: (token: string) => {
    try { token ? localStorage.setItem(TOKEN, token) : localStorage.removeItem(TOKEN) } catch { /* storage blocked */ }
  },
}

/** The session cookie is HttpOnly; this header is the CSRF check. */
const authHeader = (): Record<string, string> => ({ 'X-Requested-With': 'code-court' })

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly retryable: boolean,
    readonly status: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, {
      method: 'POST',
      headers: { ...authHeader(), ...(body && !(body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}) },
      body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError('NETWORK', 'Check your connection and that the server is running.', true, 0)
  }

  const data: unknown = await response.json().catch(() => null)

  if (response.status === 401 && session.get()) {
    session.set('') // expired or revoked: return to the sign-in screen
    window.location.reload()
  }
  if (response.ok && data !== null) return data as T

  const envelope = data as { code?: unknown; message?: unknown; retryable?: unknown } | null
  if (envelope && typeof envelope.code === 'string') {
    throw new ApiError(
      envelope.code,
      typeof envelope.message === 'string' ? envelope.message : '',
      envelope.retryable === true,
      response.status,
    )
  }
  // Proxy failures and FastAPI's own validation errors do not use the envelope.
  throw new ApiError(
    'UNEXPECTED_RESPONSE',
    `The server returned an unexpected response (${response.status}).`,
    response.ok || response.status >= 500,
    response.status,
  )
}

const trialPath = (trialId: string) => `/trials/${encodeURIComponent(trialId)}`

export const api = {
  async history(page: number): Promise<History> {
    const response = await fetch(`${BASE}/report-cards?page=${page}`, { headers: authHeader() })
    if (!response.ok) throw new Error('history')
    return response.json()
  },
  async updatePlan(id: string, body: { hours?: 24 | 48; done?: string[] }): Promise<void> {
    const response = await fetch(`${BASE}/report-cards/${encodeURIComponent(id)}/plan`, {
      method: 'PATCH', headers: { ...authHeader(), 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
    if (!response.ok) throw new Error('plan')
  },
  signIn: (mode: 'login' | 'register', email: string, password: string) =>
    post<{ ok: boolean; verify?: boolean }>(`/auth/${mode}`, { email, password }),
  forgot: (email: string) => post<{ ok: boolean }>('/auth/forgot', { email }),
  resetPassword: (token: string, password: string) => post<{ ok: boolean }>('/auth/reset', { token, password }),
  verifyEmail: (token: string) => post<{ ok: boolean }>('/auth/verify', { token }),
  signOut: () => post<{ ok: boolean }>('/auth/logout'),
  /** 'out' only when the server requires accounts and there is no valid session. */
  async authState(): Promise<'open' | 'in' | 'out'> {
    const response = await fetch(`${BASE}/auth/me`, { headers: authHeader() })
    if (response.status === 401) return 'out'
    if (!response.ok) throw new Error('auth')
    return (await response.json()).required ? 'in' : 'open'
  },
  transcribe: (audio: Blob, language: Language) => {
    const form = new FormData()
    form.append('file', audio, 'answer')
    form.append('language', language)
    return post<{ transcript: string }>('/voice/transcribe', form)
  },
  async synthesize(text: string, language: Language): Promise<Blob> {
    const response = await fetch(`${BASE}/voice/synthesize`, {
      method: 'POST',
      headers: { ...authHeader(), 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, language }),
    })
    if (!response.ok) throw new Error('tts')
    return response.blob()
  },
  createTrial: (body: CreateTrialRequest) => post<CreateTrialResponse>('/trials', body),
  async trialState(trialId: string): Promise<TrialSnapshot> {
    const response = await fetch(`${BASE}${trialPath(trialId)}`, { headers: authHeader() })
    if (!response.ok) throw new ApiError('RESTORE', 'Could not restore the trial.', response.status >= 500, response.status)
    return response.json()
  },
  cancel: (trialId: string) => post<{ ok: boolean }>(`${trialPath(trialId)}/cancel`),
  prepare: (trialId: string) =>
    post<{ prepared: number; total: number; ready: boolean; stage?: string }>(`${trialPath(trialId)}/prepare`),
  nextQuestion: (trialId: string) => post<TrialQuestion>(`${trialPath(trialId)}/question`),
  submitAnswer: (trialId: string, body: SubmitAnswerRequest) =>
    post<SubmitAnswerResponse>(`${trialPath(trialId)}/answer`, body),
}
