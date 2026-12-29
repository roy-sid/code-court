// Mirrors backend/app/schemas/trial.py. Do not add fields the backend does not send.

export interface ExamConfig {
  question_count: number
  difficulty: 'easy' | 'medium' | 'hard' | null
  question_type: 'implementation' | 'decisions' | 'mixed'
  mode: 'standard' | 'shuffle' | 'third_degree'
}

export interface Card {
  id: string; repo: string; date: string; score: number; passed: boolean; mastery: number
  status: string; due_at: string | null; missed?: boolean; done: string[]; study_topics: string[]
  by_category?: Record<string, number>; by_importance?: Record<string, number>
  topics?: { topic: string; score: number }[]; strengths?: string[]; weaknesses?: string[]
  comparison?: { comparable: boolean; previous_score: number; concepts?: { concept: string; status: string }[] }
  questions: { question: string; answer: string; evaluation: { verdict?: string; score: number; overall_feedback: string; strengths: string[]; improvements: string[]; false_claims: { claim: string; explanation: string }[] }
    file: string; source: string; start_line: number; reference_points: { accept?: string; why?: string; text: string; lines: number[] }[] }[]
}

export interface History {
  stats: { total: number; passed: number; failed: number; average: number | null; latest: number | null; mastery: number | null }
  pages: number
  items: Card[]
}

export interface CreateTrialRequest extends Partial<ExamConfig> {
  retrial_of?: string
  repo_url: string
  language: Language
}

export type Language = 'hinglish' | 'english' | 'hindi'

export interface CreateTrialResponse {
  trial_id: string
  repo: string
  candidate_count: number
  commit_sha?: string | null
}

export interface TrialQuestion {
  question_id: string
  number: number
  total?: number
  importance?: 'critical' | 'important' | 'advanced'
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

export interface TrialReport {
  score: number
  passed: boolean
  mastery: number
  round_scores: number[]
  study_topics: string[]
}

export interface SubmitAnswerResponse {
  report?: TrialReport | null
  question_id: string
  answer_received: boolean
  evaluation_status: 'completed'
  round_number: number
  trial_finished: boolean
  evaluation: Evaluation
}

export interface TrialSnapshot {
  trial_id: string
  repo: string
  language: Language
  stage: 'ready' | 'busy' | 'awaiting_answer' | 'judged' | 'finished'
  question: TrialQuestion | null
  answer: string | null
  response: SubmitAnswerResponse | null
}
