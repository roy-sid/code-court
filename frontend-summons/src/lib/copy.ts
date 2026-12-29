import type { TrialQuestion, Verdict } from '@/api/types'
import type { TrialState } from '@/trial/store'

export const categoryLabel: Record<TrialQuestion['category'], string> = {
  edge_case: 'Edge case',
  failure: 'Failure',
  tradeoff: 'Trade-off',
}

export const difficultyLabel: Record<TrialQuestion['difficulty'], string> = {
  easy: 'Easy',
  medium: 'Medium',
  hard: 'Hard',
}

export const verdictWords: Record<Verdict, string[]> = {
  correct: ['Correct'],
  partially_correct: ['Partly', 'correct'],
  incorrect: ['Incorrect'],
}

const headlines: Record<string, string> = {
  BAD_REPO: 'That repository could not be loaded',
  NO_PYTHON: 'No Python to examine',
  LIMIT: 'The court is full',
  BUSY: 'The court is still busy',
  SARVAM_UNAVAILABLE: 'The judge is unavailable',
  EVALUATION_FAILED: 'The judge could not rule',
  NO_VALID_QUESTION: 'No question could be drawn up',
  TRIAL_NOT_FOUND: 'This trial has expired',
  WRONG_STAGE: 'The court has moved on',
  INVALID_ANSWER: 'Write an answer first',
  ANSWER_TOO_LONG: 'That answer is too long',
  NOT_ENOUGH_FUNCTIONS: 'Not enough code to examine',
  GITHUB_RATE_LIMIT: 'GitHub is rate limiting us',
  GITHUB_UNAVAILABLE: 'GitHub is unreachable',
  REPO_FORBIDDEN: 'GitHub refused access',
  SARVAM_MISCONFIGURED: 'The judge is not set up',
  COURT_TIMEOUT: 'The judge took too long',
  MODEL_OUTPUT_INVALID: 'The judge spoke unclearly',
  QUESTION_CALL_LIMIT: 'No question could be drawn up',
  QUESTION_BUDGET_EXHAUSTED: 'No question could be drawn up',
  EVALUATION_CALL_LIMIT: 'The judge could not rule',
  EVALUATION_BUDGET_EXHAUSTED: 'The judge could not rule',
  NETWORK: 'No connection to the court',
}

export function errorCopy(error: NonNullable<TrialState['error']>) {
  return {
    headline: headlines[error.code] ?? 'Something went wrong',
    detail: error.message,
  }
}

/** Matches what the backend accepts: an https github.com URL with owner and repo. */
export function isGithubRepoUrl(value: string): boolean {
  try {
    const url = new URL(value)
    const [owner, repo] = url.pathname.split('/').filter(Boolean)
    const name = /^[A-Za-z0-9_.-]+$/
    return (
      url.protocol === 'https:' &&
      url.hostname === 'github.com' &&
      !!owner &&
      !!repo &&
      name.test(owner) &&
      name.test(repo)
    )
  } catch {
    return false
  }
}
