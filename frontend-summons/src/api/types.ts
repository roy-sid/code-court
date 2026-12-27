// Mirrors backend/app/schemas/trial.py. Do not add fields the backend does not send.

export interface CreateTrialRequest {
  repo_url: string
  language: Language
}

export type Language = 'hinglish' | 'english' | 'hindi'

export interface CreateTrialResponse {
  trial_id: string
  repo: string
  candidate_count: number
}

export interface TrialQuestion {
  question_id: string
  number: number
  question: string
  category: 'edge_case' | 'failure' | 'tradeoff'
  difficulty: 'easy' | 'medium' | 'hard'
  file: string
  function: string
  start_line: number
  end_line: number
  source: string
}

export interface SubmitAnswerRequest {
  question_id: string
  answer: string
}

export type Verdict = 'correct' | 'partially_correct' | 'incorrect'

export interface FalseClaim {
  claim: string
  explanation: string
  /** Absolute line numbers in the file, within start_line..end_line. */
  source_lines: number[]
}

export interface Evaluation {
  score: number
  verdict: Verdict
  strengths: string[]
  improvements: string[]
  false_claims: FalseClaim[]
  overall_feedback: string
}

export interface SubmitAnswerResponse {
  question_id: string
  answer_received: boolean
  evaluation_status: 'completed'
  round_number: number
  trial_finished: boolean
  evaluation: Evaluation
}
