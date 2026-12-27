import type {
  CreateTrialRequest,
  Language,
  CreateTrialResponse,
  SubmitAnswerRequest,
  SubmitAnswerResponse,
  TrialQuestion,
} from './types'

const BASE = '/api/v1'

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
      headers: body && !(body instanceof FormData) ? { 'Content-Type': 'application/json' } : undefined,
      body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError('NETWORK', 'Check your connection and that the server is running.', true, 0)
  }

  const data: unknown = await response.json().catch(() => null)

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
  transcribe: (audio: Blob, language: Language) => {
    const form = new FormData()
    form.append('file', audio, 'answer')
    form.append('language', language)
    return post<{ transcript: string }>('/voice/transcribe', form)
  },
  async synthesize(text: string, language: Language): Promise<Blob> {
    const response = await fetch(`${BASE}/voice/synthesize`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, language }),
    })
    if (!response.ok) throw new Error('tts')
    return response.blob()
  },
  createTrial: (body: CreateTrialRequest) => post<CreateTrialResponse>('/trials', body),
  nextQuestion: (trialId: string) => post<TrialQuestion>(`${trialPath(trialId)}/question`),
  submitAnswer: (trialId: string, body: SubmitAnswerRequest) =>
    post<SubmitAnswerResponse>(`${trialPath(trialId)}/answer`, body),
}
