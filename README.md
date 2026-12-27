# Code Court

**Your code. Your defence. Your verdict.**

Code Court is a backend-only MVP for an AI-powered technical examination platform where developers defend their own code. It downloads public Python GitHub repositories, analyses source code statically with Python's `ast` module, selects candidate functions, generates source-grounded technical questions with validated expected answer points, evaluates submitted explanations, and delivers a verdict with deterministic scoring.

> **Project status:** Backend-only FastAPI MVP. There is no frontend UI, database, authentication layer, or HTTP voice workflow implemented yet.

---

## Problem and Solution

**Problem:** Modern coding assistants make it easy to generate working code, but generic quizzes do not verify whether a developer actually understands the implementation, edge cases, and failure modes inside their own repository.

**Solution:** Code Court turns a developer's public Python repository into a structured three-round examination:

- Grounds questions in real function source code with absolute line numbers instead of generic trivia.
- Validates generated expected answer points both deterministically and with an independent model-based reviewer before showing a question.
- Keeps the answer key private on the backend and sanitizes user-facing evaluation text.
- Separates semantic judgement (LLM) from numerical scoring (deterministic Python formula).
- Never executes submitted repository code.

---

## How Code Court Works

1. **Create a trial (`POST /api/v1/trials`)** — Validates the public HTTPS GitHub URL, checks capacity (max 50 active trials), downloads the repository ZIP archive for its default branch, extracts eligible `.py` files, runs AST static analysis, and selects up to 10 candidate functions.
2. **Generate a question (`POST /api/v1/trials/{trial_id}/question`)** — Takes up to 2 unused candidate functions, formats the function source with absolute repository line numbers, generates one structured question and 2–3 expected answer points via Sarvam (`sarvam-105b`), validates structure and cited lines deterministically, and runs answer-key validation. Private expected points stay server-side; the client receives only the question and relevant function source.
3. **Submit and evaluate an answer (`POST /api/v1/trials/{trial_id}/answer`)** — Validates trial stage, active `question_id`, and non-empty answer; locks the trial; invokes the AI Judge against the source code, question, and private expected points; validates the structured review and false-claim line references; computes score and verdict deterministically; sanitizes user-facing text; commits the result atomically; and returns public feedback.
4. **Complete the trial** — Each trial supports up to 3 rounds without reusing functions. After round 3 is evaluated, the trial moves to `finished`.

---

## Key Implemented Features

- **Public GitHub ingestion without execution** — Fetches metadata and ZIP archives via the GitHub REST API, rejects private/missing repositories, enforces size and file-count limits (10 MB compressed archive, 20 MB cumulative uncompressed content, 500 KB per file, 100 `.py` files), rejects symlinks and path traversal (`..` / absolute paths), and ignores dependency/build directories (`.git`, `.venv`, `venv`, `__pycache__`, `node_modules`, `site-packages`, `dist`, `build`).
- **Python AST analysis** — Parses files with `ast.parse()` (recording `AnalysisError` per unparseable file without halting repository analysis) and extracts functions/async functions, classes, imports, decorators, type annotations, docstrings, source segments, and scope-isolated return statements and function calls via `FunctionEvidenceVisitor`.
- **Deterministic function selection** — Excludes `tests`, `test`, `__pycache__`, `site-packages`, `test_*.py`, `__init__.py`, and functions shorter than 4 lines; scores complexity AST nodes (`if`, `for`, `async for`, `while`, `try`, `assert`, `raise`, boolean ops, `match`), multiple return paths, calls, argument annotations, and docstrings; ranks deterministically by `(-score, file_path, line)`.
- **Structured question generation and guardrails** — Enforces Pydantic schemas (`extra="forbid"`), line-numbered source prompts, `^p\d+$` point IDs, unique point IDs and supporting lines, substantive line checks, and bounded retries (2 attempts per candidate, up to 2 candidates per request).
- **Answer-key validation** — Runs an independent reviewer prompt via Sarvam to check whether the visible source supports each expected point and rejects the question if `answerable` is not `true` or any point is unsupported.
- **Stateful trial manager** — Explicit stages, per-trial non-blocking `threading.Lock`, 3-round cap, no candidate reuse across rounds, 2-hour inactivity expiry (skipping locked trials), and a 50-trial cap.
- **AI Judge with deterministic scoring and privacy sanitization** — Independent per-point statuses, validated false-claim line references, Python-computed scores/verdicts, atomic result commit, retryable failure recovery preserving the original answer, and deterministic redaction of internal point IDs and verbatim rubric text in public feedback.
- **Sarvam voice methods (service-level only)** — `SarvamService` includes `transcribe_audio()` (`saaras:v4`) and `synthesize_speech()` (`bulbul:v4-flash`), ready for future API wiring.

---

## Architecture

```mermaid
flowchart TD
    Client["API Client"] --> API["FastAPI App (app/main.py, app/api/routes.py)"]

    API --> TrialMgr["TrialManager (in-memory store + per-trial locks)"]
    API --> RepoSvc["Repository Service (repository_service.py)"]
    RepoSvc --> GitHub["GitHub REST API (ZIP download)"]
    API --> AnalysisSvc["AST Analysis Service (analysis_service.py)"]
    API --> Selector["Function Selector (function_selector.py)"]

    TrialMgr --> QGen["Question Service (question_service.py)"]
    QGen --> Guardrails["Question Guardrails (question_guardrails.py)"]
    QGen --> AKVal["Answer-Key Service (answer_key_service.py)"]

    TrialMgr --> EvalSvc["Answer Evaluation Service (answer_evaluation_service.py)"]

    QGen --> Sarvam["SarvamService (sarvam_service.py)"]
    AKVal --> Sarvam
    EvalSvc --> Sarvam
    Sarvam --> SarvamAPI["Sarvam API (sarvam-105b)"]
```

*(Repository download is awaited asynchronously; CPU-bound AST analysis and function selection run via `run_in_threadpool`; question generation and evaluation use synchronous routes matching the synchronous `SarvamService` client.)*

---

## Technology Stack

- **Runtime:** Python `>=3.11`
- **Web Framework:** FastAPI, Uvicorn (`uvicorn[standard]`), Starlette
- **Validation & Configuration:** Pydantic, `pydantic-settings`, `python-dotenv`
- **HTTP Client:** `httpx` (async GitHub API calls and FastAPI `TestClient`)
- **Uploads:** `python-multipart` *(declared in `pyproject.toml`; no upload endpoint exists yet)*
- **AI Provider SDK:** `sarvamai`
  - **LLM:** `sarvam-105b` (configurable via `SARVAM_MODEL`), `chat.completions_v2` with `response_format={"type": "json_object"}`, `temperature=0.3`, `reasoning_effort="low"`, `max_tokens=4000`, 60s client timeout
  - **STT (service-level only):** `saaras:v4`, `language_code="en-IN"`, `mode="transcribe"`, default `input_audio_codec="ogg"`
  - **TTS (service-level only):** `bulbul:v4-flash`, speaker `girish_en_documentary`, `language_code="en-IN"`, `pitch=-0.35`, `pace=0.90`, MP3 output decoded from base64
- **Static Analysis:** Python standard library `ast`
- **Storage:** In-memory dictionary (`TrialManager._trials`) with `threading.Lock`
- **Packaging & Testing:** `uv` (`pyproject.toml`, `uv.lock`), `pytest`

---

## Repository Structure

```text
code-court/
├── .gitignore
├── README.md
├── frontend/                              # Empty (frontend not implemented yet)
├── tests/                                 # Empty
└── backend/
    ├── .env.example
    ├── pyproject.toml
    ├── uv.lock
    ├── app/
    │   ├── main.py                        # FastAPI app, TrialError handler, /health
    │   ├── api/
    │   │   └── routes.py                  # /api/v1 trial endpoints
    │   ├── core/                          # Empty placeholder package
    │   ├── models/                        # Empty placeholder package
    │   ├── schemas/
    │   │   ├── question.py                # Question & ExpectedPoint schemas
    │   │   └── trial.py                   # API request, response & error schemas
    │   └── services/
    │       ├── repository_service.py      # GitHub URL validation & ZIP extraction
    │       ├── analysis_service.py        # Python AST static analysis & visitor
    │       ├── function_selector.py       # Deterministic candidate ranking
    │       ├── question_service.py        # Prompting, retries & candidate fallback
    │       ├── question_guardrails.py     # Deterministic JSON/schema/line checks
    │       ├── answer_key_service.py      # Model-based answer-key review
    │       ├── answer_evaluation_service.py # AI Judge, scoring & redaction
    │       ├── trial_service.py           # In-memory TrialManager & locking
    │       └── sarvam_service.py          # Sarvam LLM, STT & TTS client wrapper
    └── tests/
        ├── test_api.py                    # Health check & /ask removal (2 tests)
        ├── test_question.py               # Schema, guardrails & generation (41 tests)
        ├── test_answer_key.py             # Answer-key review & fallback (22 tests)
        ├── test_trials.py                 # Lifecycle, locking & recovery (30 tests)
        └── test_answer_evaluation.py      # Scoring, validation & privacy (27 tests)
```

---

## API Reference

All trial routes are mounted under `/api/v1`. The earlier unrestricted `POST /api/v1/ask` endpoint has been removed and returns `404`.

### `GET /health`

Health-check endpoint.

**Response — `200 OK`**

```json
{
  "status": "healthy",
  "service": "code-court"
}
```

### `POST /api/v1/trials`

Downloads a public Python GitHub repository, analyses it statically, selects up to 10 candidate functions, and creates a trial in the `ready` stage.

**Request**

```json
{
  "repo_url": "https://github.com/owner/repo"
}
```

**Response — `201 Created`**

```json
{
  "trial_id": "a1b2c3d4e5f6...",
  "repo": "owner/repo",
  "candidate_count": 10
}
```

### `POST /api/v1/trials/{trial_id}/question`

Generates and validates the next examination question for the trial. No request body is required. Allowed only from `ready` or `judged` with fewer than 3 rounds completed.

**Response — `200 OK`**

```json
{
  "question_id": "f6e5d4c3b2a1...",
  "number": 1,
  "question": "What happens when the timeout parameter is negative?",
  "category": "edge_case",
  "difficulty": "medium",
  "file": "src/example.py",
  "function": "example_function",
  "start_line": 10,
  "end_line": 30,
  "source": "def example_function(...):\n    ..."
}
```

Private fields (`expected_points`, `answer_key_validation`, internal prompts, raw model output, and stack traces) are never returned.

### `POST /api/v1/trials/{trial_id}/answer`

Submits the candidate's answer for the active question, runs AI evaluation, stores the full internal result in the trial round, and returns sanitized feedback. Allowed only from `awaiting_answer` with the matching active `question_id`.

**Request**

```json
{
  "question_id": "f6e5d4c3b2a1...",
  "answer": "Negative values fall back to the default timeout of 5."
}
```

**Response — `200 OK`**

```json
{
  "question_id": "f6e5d4c3b2a1...",
  "answer_received": true,
  "evaluation_status": "completed",
  "round_number": 1,
  "trial_finished": false,
  "evaluation": {
    "score": 75,
    "verdict": "partially_correct",
    "strengths": [
      "Correctly identified the fallback return value."
    ],
    "improvements": [
      "Explain the condition that triggers the fallback."
    ],
    "false_claims": [],
    "overall_feedback": "Your explanation covers the fallback behaviour but misses the boundary check."
  }
}
```

### Error Handling

Domain errors return a consistent JSON structure:

```json
{
  "code": "ERROR_CODE",
  "message": "Human-readable explanation",
  "retryable": false
}
```

| HTTP | Code | Retryable | Condition |
|---:|---|---|---|
| `400` | `BAD_REPO` | `false` | Invalid GitHub URL, private/missing repository, or GitHub HTTP error |
| `404` | `TRIAL_NOT_FOUND` | `false` | Unknown or expired trial ID |
| `409` | `BUSY` | `true` | Another request currently holds the per-trial lock |
| `409` | `WRONG_STAGE` | `false` | Invalid stage transition, stale/mismatched `question_id`, already evaluated round, conflicting answer during retry, or 4th question attempt |
| `422` | `NO_PYTHON` | `false` | No eligible Python files, analysis failure / 0 analysed files, or 0 candidate functions |
| `422` | `INVALID_ANSWER` | `false` | Empty or whitespace-only answer |
| `429` | `LIMIT` | `false` | Active trial limit (50) reached |
| `502` | `SARVAM_UNAVAILABLE` | `true` | Sarvam unavailable or unexpected error during generation/evaluation |
| `502` | `EVALUATION_FAILED` | `true` | Malformed/invalid evaluation output, metadata lookup error, or public response construction failure |
| `503` | `NO_VALID_QUESTION` | `true` / `false` | No valid question generated (`retryable: false` when no unused candidates remain) |

*(Missing or malformed JSON request fields still return FastAPI's standard `422` validation payload.)*

---

## Question Generation and Answer-Key Validation

### 1. Question Generation and Deterministic Guardrails

- Source code is formatted as `line_number|code` using absolute repository line numbers so the model references real lines directly rather than copying code quotations.
- `SYSTEM_PROMPT` requests one question in `edge_case`, `failure`, or `tradeoff`, a difficulty (`easy`, `medium`, or `hard`), a single `evidence_line`, and 2–3 structured `expected_points`.
- Each `ExpectedPoint` enforces:
  - `id`: matches `^p\d+$`, unique across the question.
  - `text`: non-empty after stripping whitespace.
  - `lines`: one or more unique positive absolute line numbers (`>= 1`).
- `question_guardrails.py` parses JSON, validates with Pydantic (`extra="forbid"`, question length 10–500 chars), checks that `evidence_line` and every expected-point supporting line exist within `[start_line, end_line]` and `source.splitlines()`, and rejects blank, comment-only (`#...`), standalone `try:`/`else:`/`elif:`, and bracket-only lines.
- Generation retries up to **2 attempts per candidate** with corrective feedback on attempt 2, across at most **2 candidate functions per request**.

### 2. Answer-Key Validation

- Before a question can be returned, `answer_key_service.py` sends the complete numbered source, generated question, and expected points to Sarvam acting as an independent reviewer instructed to try to disprove each point.
- Deterministic validation enforces valid JSON, `StrictBool` values for `answerable` and `supported`, `extra="forbid"`, non-empty stripped reasons, and an exact one-to-one match for every supplied point ID.
- A question is accepted only when `answerable` is `true` **and** every point is supported. Rejected keys are never partially trimmed or exposed; the service fails closed and tries the next candidate (raising `NoValidQuestionError` / `503 NO_VALID_QUESTION` if exhausted).

*These checks improve reliability but do not guarantee semantic correctness.*

---

## AI Judge and Deterministic Scoring

### Evaluation Process

`answer_evaluation_service.py` evaluates each candidate answer against the question, optional category/difficulty, file path, function name, complete numbered function source, private expected points, and candidate explanation.

- The judge is instructed to evaluate technical correctness (not keyword matching), credit valid alternative phrasing and concise complete answers, distinguish missing concepts from incorrect explanations, ground false claims in visible source lines, and omit numerical scores or verdicts.
- Response validation enforces valid JSON, `extra="forbid"`, non-empty stripped strings, valid statuses, exact one-to-one expected-point ID matching (no missing, duplicate, or unknown IDs), non-empty expected-point lists, and `false_claims[].source_lines` strictly within `[start_line, end_line]` and existing source lines.

### Point Statuses and Deterministic Scoring

| Status | Meaning | Weight |
|---|---|---:|
| `covered` | Correctly explains the expected concept | `1.0` |
| `partial` | Shows some understanding but misses an important part | `0.5` |
| `missing` | Does not address the expected concept | `0.0` |
| `incorrect` | Contradicts the expected concept or is technically wrong | `0.0` |

Score is computed in Python with equal weighting:

$$\text{score} = \operatorname{round}\left(\frac{\text{earned points}}{\text{total expected points}} \times 100\right)$$

Verdict thresholds:

| Score Range | Verdict |
|---|---|
| `80–100` | `correct` |
| `50–79` | `partially_correct` |
| `0–49` | `incorrect` |

False claims are returned in feedback without an additional score penalty.

### Public Evaluation Privacy

`to_public_evaluation()` is the single boundary converting `InternalEvaluationResult` into public API output:

- Strips `point_reviews` (and internal `point_id`s) completely.
- Scans all user-facing text fields (`overall_feedback`, `strengths`, `improvements`, `false_claims.claim`, `false_claims.explanation`) for internal point IDs (case-insensitive word-boundary match) and normalized verbatim expected-point text (exact match, or substring match for rubric texts of 12+ characters).
- Replaces only affected entries with safe generic text (deduplicating repeated fallbacks) while preserving safe technical feedback and leaving the stored internal result unmodified.

---

## Trial Lifecycle, Retry Behaviour and Concurrency

```mermaid
stateDiagram-v2
    [*] --> ready: POST /trials
    ready --> busy: POST /question
    judged --> busy: POST /question (round < 3)
    busy --> awaiting_answer: Question validated
    busy --> ready: Round 1 generation failed
    busy --> judged: Round 2-3 generation failed
    awaiting_answer --> busy: POST /answer
    busy --> awaiting_answer: Evaluation failed (answer preserved)
    busy --> judged: Round 1-2 evaluated
    busy --> finished: Round 3 evaluated
    finished --> [*]
```

- **Limits:** Maximum `50` active trials (`429 LIMIT`), `2`-hour inactivity expiry (`404 TRIAL_NOT_FOUND`), and `3` rounds per trial (`409 WRONG_STAGE` on a 4th question).
- **Concurrency:** Each trial has a `threading.Lock` acquired non-blocking (`409 BUSY` if held) and always released in `finally`. A separate registry lock protects `_trials` lookups and expiry cleanup; locked trials are never evicted during expiry sweeps.
- **Candidate handling:** Examined functions are never reused within the same trial (including fallback candidates that succeeded). `NoValidQuestionError` advances `next_candidate` past the failed slice; infrastructure errors (`SARVAM_UNAVAILABLE`) leave `next_candidate` unchanged.
- **Evaluation failure and retry:** Metadata lookup, evaluation, `to_public_evaluation()`, and response payload construction all run inside a guarded block before committing `round.result`, `trial.stage`, or `trial.touched_at`. If any step fails:
  - `round.result` stays `None` and the submitted `round.answer` is preserved.
  - `question_id`, `next_candidate`, and `expected_points` remain unchanged.
  - `trial.stage` is restored to `awaiting_answer` (including on `BaseException`, which is re-raised without swallowing).
  - Retrying with the same `question_id` and same trimmed answer re-evaluates the preserved submission; sending a different answer or requesting a new question returns `409 WRONG_STAGE`.
  - Once `round.result` is committed, duplicate submissions cannot overwrite the answer or evaluation.

---

## Local Installation and Setup

### Prerequisites

- Python `>=3.11`
- [`uv`](https://docs.astral.sh/uv/)

### Steps

1. Clone the repository and move into `backend/`:

   ```bash
   git clone https://github.com/roy-sid/code-court.git
   cd code-court/backend
   ```

2. Install dependencies from `pyproject.toml` and `uv.lock`:

   ```bash
   uv sync
   ```

3. Copy `.env.example` to `.env`:
3. Configure environment variables:

   ```bash
   cp .env.example .env
   ```

   Open `.env` and set your own `SARVAM_API_KEY`. This key is required for live Sarvam API calls (question generation, answer-key validation, evaluation, and voice methods), but is not required for running the mocked unit tests.

---

## Environment Variables

Defined in `backend/.env.example`:

| Variable | Default / Example | Required | Description |
|---|---|---|---|
| `SARVAM_API_KEY` | *(empty)* | For live Sarvam calls | API key for the Sarvam AI SDK. Not required when running mocked unit tests. |
| `SARVAM_MODEL` | `sarvam-105b` | Optional | Sarvam reasoning model used for question generation, answer-key validation, and evaluation. |

Do not commit `.env` files; `.gitignore` excludes `.env` and `.env.*` while keeping `.env.example`.

---

## Running the Backend

From `backend/`:

```bash
uv run uvicorn app.main:app --reload
```

By default, Uvicorn serves the API at `http://127.0.0.1:8000` (health check at `GET /health`, interactive OpenAPI docs at `GET /docs`).

---

## Running the Test Suite

From `backend/`:

```bash
uv run pytest -q
```

- **Current result:** `122 passed, 1 warning` (`StarletteDeprecationWarning` from `fastapi/testclient.py`).
- All external GitHub and Sarvam API calls are mocked; running the suite requires no network access or API key.

---

## Current Limitations

- **Backend-only MVP:** `frontend/` is empty; there is no web UI yet.
- **Voice is service-level only:** `SarvamService.transcribe_audio()` and `synthesize_speech()` are not exposed through HTTP endpoints, have no automated unit tests, and have no browser recording/playback integration.
- **In-memory storage & process-local locking:** Trials and results are lost on restart and cannot be shared across multiple workers or instances.
- **Public Python repositories only:** Private repositories, ZIP upload endpoints, and non-Python languages are not supported.
- **No authentication or rate limiting:** Beyond the 50-trial cap and 2-hour inactivity TTL, there is no user identity or abuse protection.
- **Live AI quality not automatically validated:** Automated tests mock all Sarvam calls. Generation, answer-key review, and evaluation all share `sarvam-105b` (potential correlated errors), and consistency across repeated live runs has not been benchmarked.
- **Deterministic checks ≠ semantic proof:** Line checks filter blank, comment-only, standalone `try:`/`else:`/`elif:`, and bracket-only lines (not `finally:`, `except:`, or `pass`); false-claim lines are checked for existence within the function only.
- **Rubric sanitization scope:** Deterministic checks block internal point IDs and exact/normalized verbatim expected-point text, not paraphrased concept disclosure inherent to constructive feedback.
- **Static analysis & selector nuances:** `ast.walk()` counts class methods in file-level `functions`, `argument_annotations` omits `*args`/`**kwargs`, and `function_selector.py` can favour longer functions due to AST node counts.
- **Minor error/packaging details:** `routes.py` matches `"no eligible python"` in `RepositoryError` text to separate `422 NO_PYTHON` from `400 BAD_REPO`; malformed/missing request body fields return FastAPI's default `422` format; `httpx` is listed under `[dependency-groups] dev` in `pyproject.toml` despite runtime imports.

---

## Potential Future Improvements

- Frontend courtroom interface for repository submission, code display, and feedback.
- Voice API endpoints and end-to-end turn-based audio workflow (recording, upload validation, editable transcript, TTS playback).
- Persistent storage (e.g., PostgreSQL) and distributed locking for multi-worker deployments.
- Authentication, per-user rate limiting, and structured repository error subclasses.
- Calibration dataset and live evaluation benchmarking (including separate models or stronger focus-block selection).
- ZIP upload support and broader static analysis coverage (scope/call resolution, `*args`/`**kwargs` annotations).
- Targeted learning tasks, retrial rounds, and examination history.
