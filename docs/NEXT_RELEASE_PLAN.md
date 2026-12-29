# Code Court: next release, architecture and implementation plan

Based on the uploaded source. Phase 1 is implemented (see `PHASE1_CHANGES.md`); everything
else here is a design, not code.

## 1. What the product has to do

Examine a developer on their own repository: generate source-grounded questions, grade answers
against a rubric fixed before the answer, score deterministically, and turn failures into a
study plan with a timed retest. Priority order: correctness, grounding, accurate grading,
deterministic scoring, safe state changes, persistence and ownership, maintainability, UX.

## 2. Existing architecture

React/TypeScript/Vite (`frontend-summons`) → Vercel rewrite of `/api` → one FastAPI process on Render.

| Layer | Files | Does |
|---|---|---|
| HTTP | `main.py`, `api/routes.py`, `api/voice.py` | Request IDs, typed errors, 3 trial and 2 voice endpoints |
| Ingestion | `repository_service.py` | Default-branch zip; 10 MB archive, size and file-count limits |
| Analysis | `analysis_service.py`, `function_selector.py` | `ast` parsing; top 10 functions by branch-count score |
| Questions | `question_service.py`, `question_guardrails.py`, `answer_key_service.py` | Generate, validate, separate model review of the rubric |
| Grading | `answer_evaluation_service.py` | Per-point status; backend computes score and verdict |
| State | `trial_service.py` | In-memory trials, 3 rounds, 50 max, 2 h expiry, per-trial lock |
| Providers | `llm.py`, `sarvam_service.py`, `gemini_service.py` | Call budget, deadlines, error types |

### Trial lifecycle today

`POST /trials` fetches and analyses the repository and returns `trial_id` →
`POST /trials/{id}/question` moves READY/JUDGED → BUSY → AWAITING_ANSWER →
`POST /trials/{id}/answer` grades and moves to JUDGED, or FINISHED after round 3.
A repeated question or answer request replays the stored response.

## 3. Verified failure paths

Reproduced on the uploaded code with a stand-in model, then fixed in Phase 1:

1. A reply repeating one expected point, twice over, permanently ended a 4-function trial.
2. An out-of-range false-claim line failed grading after one call, with no repair.
3. Empty `source_lines` did the same.
4. The answer-key repair prompt contained a literal `\n` in place of line breaks.

How often real Sarvam produces such replies is **unknown**. Measure it with
`scripts/reliability_probe.py` before and after switching schema mode off.

## 4. Implemented and missing

| Spec | State |
|---|---|
| F1 reliability, F14 one grading call per answer with rubric | F1 done, live check pending. F14 partly: rubric points and per-point grading exist; reference answers and evidence refs per point do not |
| F2 question bank, F3 batch generation, F4 configuration | Missing: one question at a time, fixed at 3 |
| F5 scoring | Deterministic score exists; no pass mark, critical-question rule or version |
| F6 report card, F12 | Missing |
| F7 accountability, F13; F9 dashboard; F10 comparison | Missing |
| F8 accounts and database | Missing: no login, no rate limit, state lost on restart |
| F11 preparation screens, F15 onboarding | Missing |

## 5. Proposed architecture

Stay with one FastAPI service (no microservices). Add PostgreSQL, managed authentication and a
database-backed preparation job.

```
React ──JWT──> FastAPI ──> routes ──> services (bank, trial, scoring, accountability)
                                        │            └─> provider interface (Sarvam, Gemini)
                                        └─> repositories (SQLAlchemy) ──> PostgreSQL
                           preparation worker (same codebase) ──polls──> preparation_jobs
```

Decisions:

- **Auth: Supabase Auth, verified on the backend** against the project's public JWKS with
  asymmetric signing keys; check signature, issuer, audience and expiry. No passwords in our code.
- **Database: PostgreSQL** (Supabase, or Neon if preferred) through SQLAlchemy 2 and Alembic.
  Only the backend connects. Enable row-level security with no client policies on every table,
  so the browser's public key cannot read them. Check the free tier's idle-pausing rule before
  relying on it for a demo.
- **Ownership:** every user query filters by `user_id` from the verified token. Return 404, not
  403, for another user's row.
- **Long preparation:** a 50-question bank cannot fit in one request. Store a job, process it in
  batches, let the client poll. Each batch commits, so a restart resumes.
- **Answer keys** never leave the backend before the answer is graded.

## 6. Database

All IDs are UUIDs; all tables have `created_at`.

| Table | Key columns | Notes |
|---|---|---|
| `users` | id (= auth subject), display_name, onboarding_version | |
| `repositories` | id, user_id FK, owner, name | unique (user_id, owner, name) |
| `analyses` | id, repository_id FK, commit_sha, selector_version, summary JSONB | unique (repository_id, commit_sha, selector_version) |
| `question_banks` | id, analysis_id FK, type, difficulty, requested_count, status | |
| `preparation_jobs` | id, bank_id FK, stage, progress, attempts, lease_until, failure_category | index (stage, lease_until) |
| `questions` | id, bank_id FK, text, category, difficulty, importance, evidence JSONB, reference_answer, why_it_matters, status, fingerprint | unique (bank_id, fingerprint) |
| `expected_points` | question_id FK, point_id, text, evidence_lines | PK (question_id, point_id) |
| `trials` | id, user_id FK, bank_id FK, mode, config JSONB, status, scoring_version, retrial_of FK, version | index (user_id, created_at) |
| `trial_questions` | trial_id FK, position, question_id FK | PK (trial_id, position) |
| `answers` | id, trial_id, question_id, text, idempotency_key | unique (trial_id, question_id) |
| `evaluations` | id, answer_id FK, status, point_reviews JSONB, score, model, attempts | one completed row per answer |
| `report_cards` | id, trial_id FK unique, commit_sha, score, rating, passed, breakdown JSONB, scoring_version | insert-only |
| `accountability_plans` | id, report_card_id FK, user_id, checklist JSONB, due_at, status, retest_trial_id | index (user_id, due_at) |

`analyses` needs the commit SHA, which ingestion does not capture today: resolve the branch to a
SHA first and download that SHA's zip.

Store only the functions cited as evidence, not the whole repository.

## 7. API

Existing three endpoints keep working until the frontend moves over. All new ones require a token.

| Method and path | Purpose |
|---|---|
| `GET /api/v1/me`, `POST /api/v1/me/onboarding` | Profile, onboarding version |
| `POST /api/v1/repositories` | Ingest and analyse at a commit |
| `POST /api/v1/banks` | Request type, difficulty, count; returns job |
| `GET /api/v1/jobs/{id}`, `POST .../cancel`, `POST .../retry` | Real preparation stages |
| `POST /api/v1/trials` | From a ready bank: standard, shuffle or third degree |
| `GET /api/v1/trials/{id}` | Resume after refresh |
| `POST /api/v1/trials/{id}/answers` | Save first, then grade; idempotent |
| `POST /api/v1/trials/{id}/answers/{aid}/retry` | Retry a failed grading only |
| `GET /api/v1/report-cards`, `/{id}` | Case files |
| `GET /api/v1/accountability`, `PATCH /{id}` | Checklist and deadline |
| `GET /api/v1/comparisons?a=&b=` | Flags differing configurations |

State machines follow the spec. Enforce transitions in one function per entity and update with
`WHERE status = ? AND version = ?`, which replaces the in-process lock.

## 8. Scoring (to agree before Phase 5)

- Keep point weights 1 / 0.5 / 0. Map stored names to the spec's: covered→correct,
  partial→partially_correct, missing and incorrect→incorrect, keeping `contradiction` to tell them apart.
- Question score: earned/possible points × 100. Trial score: mean weighted by importance
  (Critical 3, Important 2, Advanced 1).
- Pass: trial ≥ 60 **and** Critical mean ≥ 50. Record `scoring_version = 1`.
- Rating: `clamp(round(score / 10), 1, 10)`; show it with question count and difficulty.
- With two points a question can only score 0, 25, 50, 75 or 100. Ask for 3 to 4 points.

The weights and thresholds are proposals, not calibrated against any graded answers.

## 9. Sequence

| Phase | Content | Done when |
|---|---|---|
| 1 Reliability | Done in code | Live check passes; probe results recorded |
| 2 Question bank | Commit SHA; richer context; type taxonomy; reference answers; dedup and ranking; batch generation with caps | 20 validated questions from a mid-size repo; shortfall reported, never hidden |
| 3 Persistence | Migrations, repositories, resume | Restart mid-trial loses nothing; Postgres tests |
| 4 Configuration | Difficulty, type, count, modes | Invalid combinations rejected by the API |
| 5 Evaluation and report | Scoring v1, immutable report card | Golden scoring tests; report never built from a pending grading |
| 6 Auth | Supabase, ownership, per-user quotas, protect voice endpoints | Cross-user tests return 404 |
| 7 Accountability | Checklist, 24/48 h deadline, retrial link | Server-clock tests |
| 8 Dashboard | Case files, comparison | |
| 9 Frontend | Config, preparation, report, plan, onboarding | Typecheck, tests, build, browser run |

Auth comes after persistence in the spec. Do not put phase 3 data on a public URL before phase 6.

### Phase 2 starting points found in the audit

- The model sees only the function body: no decorators, class fields, imports or callers. The
  reviewer then rejects questions that depend on class state. Add that context first.
- `ast.walk` counts methods as plain functions; the selector keeps no class name.
- The selector favours long, branchy functions and does not exclude `setup.py` or docs scripts.
- A rejected candidate is dropped; feeding the reason back once would improve yield.
- Generation, review and grading use one model, so they share its mistakes.

## 10. Risks and trade-offs

| Risk | Response |
|---|---|
| Sarvam cost and latency at 50 questions (at least 2 calls each) | Per-bank budget, batches, cache banks by commit and configuration |
| Schema mode or `reasoning_effort: none` behaves differently live | Fallbacks in code; `SARVAM_STRUCTURED_OUTPUT=off`; run `live_check` |
| Small repositories cannot supply the requested count | Report the validated count and ask; never pad |
| Prompt injection from repository text | Treat source as data, strict schemas, evidence checks; not fully preventable |
| Free-tier sleep or database pause | Test before demos; paid tier if it matters |
| Scope | The deployed version stays as the fallback; merge phase by phase |

Not planned: conversational interviewer, microservices, vector database, user-supplied model keys
(the provider interface leaves room for them).
