# Code Court

### Your code. Your defence. Your verdict.

**A voice-first AI technical examination platform that puts your GitHub repository on trial.**

AI can write your code. But can you defend it?

Code Court analyses your Python repository and puts you through a technical examination. An AI judge asks questions grounded in your actual implementation and evaluates your spoken or typed answers.

Build a deeper understanding of your codebase. Practise explaining engineering decisions. Learn to defend the software you create, including code built with AI assistance.

[Live Application](https://code-court-final.vercel.app) · [Watch Demo](https://youtu.be/HLqPyIfBLeg) · [Source Code](https://github.com/roy-sid/code-court)

---

## See Code Court in Action

### Landing Page

![Code Court landing page](docs/images/landing-page.webp)

### Charge Sheet

![Code Court Charge Sheet](docs/images/charge-sheet.webp)

---

## How It Works

1. **Submit a repository:** Sign in and provide a public GitHub repository containing Python code.
2. **Configure the trial:** Choose 3–50 questions, an examination mode, and English, Hindi or Hinglish.
3. **Analyse the code:** Python AST analysis extracts relevant source context without executing submitted code.
4. **Generate questions:** Sarvam 105B generates source-grounded questions and reference answer points. Candidates pass through validation and review.
5. **Defend your code:** Answer the AI judge through your microphone or by typing. Saaras V4 transcribes spoken answers.
6. **Get evaluated:** Sarvam evaluates answers against expected concepts and repository evidence. Python calculates scores and verdicts deterministically.
7. **Review your Charge Sheet:** See your score, verdict, mastery rating, strengths, weaknesses and study recommendations.
8. **Retrial:** Schedule another examination after 24 or 48 hours to revisit weak areas and track progress.

---

## Key Features

- **Source-grounded questioning:** Questions are generated from the submitted repository rather than generic programming quizzes.
- **Examination modes:**
  - **Standard:** Follows the prepared examination order.
  - **Shuffle:** Randomises the question order.
  - **Third Degree:** Includes all successfully validated questions available from the repository, up to 50.
- **Voice and text answers:** Speak or type your technical explanations.
- **Multilingual interaction:** English, Hindi and Hinglish examination modes.
- **AI-powered evaluation:** Structured evaluation against expected answer points and source evidence.
- **Deterministic scoring:** Python controls score calculation and verdict thresholds.
- **Case Files:** Access previous examinations and detailed records.
- **Retrial accountability:** Scheduled retrials and tracking of previously missed concepts.

---

## Powered by Sarvam AI

| Product | Purpose |
|---|---|
| **Sarvam 105B** | Generates technical questions, reference answers and evaluates candidate responses. |
| **Saaras V4** | Speech-to-text transcription for spoken answers, including code-mixed Hinglish. |
| **Bulbul V4 Flash** | Text-to-speech for the AI judge's questions and feedback. |

The language model handles semantic evaluation, but it does not control trial state or calculate the final numerical score.

---

## Engineering Design

Code Court separates language-model reasoning from deterministic application logic.

**Repository analysis:** Python's AST parses source files to identify functions, classes and relevant implementation context. Submitted code is never executed.

**Question validation:** Generated questions and expected answer points undergo structural and source-evidence checks. Invalid or unsupported candidates can be rejected.

**Answer evaluation:** Structured model responses identify covered, partial, missing and incorrect expected answer points.

**Deterministic scoring:** Python calculates the final score. Passing requires:

- Overall score of at least 60/100.
- Critical-category average of at least 50/100 when Critical questions apply.

**Reliability:** Pydantic validation, bounded model retries, preserved submitted answers on evaluation failure, PostgreSQL persistence and database leases help protect examination state.

---

## Architecture

Code Court follows a modular architecture that separates repository analysis, AI-powered reasoning, speech processing and deterministic trial management.

```text
Developer
    |
    v
React + TypeScript Frontend
    |
    v
FastAPI Backend
    |
    +---- GitHub Repository Service
    |          |
    |          v
    |      Python AST Analysis
    |          |
    |          v
    |      Function Selection
    |          |
    |          v
    |      Question Generation
    |          |
    |          v
    |      Validation and Review
    |
    +---- Sarvam 105B
    |          |
    |          +---- Question Generation
    |          +---- Answer Evaluation
    |
    +---- Saaras V4 (Speech-to-Text)
    |
    +---- Bulbul V4 Flash (Text-to-Speech)
    |
    +---- Python Scoring and Trial Management
                 |
                 v
             PostgreSQL
```

### Technology Stack
### Technology Stack

- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy, Alembic
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS
- **Database:** PostgreSQL
- **AI:** Sarvam 105B, Saaras V4, Bulbul V4 Flash
- **Deployment:** Vercel and Render

---

## Run Locally

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- Node.js 18+ and npm
- PostgreSQL
- Sarvam API key

### 1. Clone the repository

```bash
git clone https://github.com/roy-sid/code-court.git
cd code-court
```

### 2. Configure the backend

```bash
cd backend
```

Create `backend/.env` from `.env.example` and configure:

```env
SARVAM_API_KEY=your_sarvam_api_key
DATABASE_URL=your_postgresql_connection_string
```

Refer to `.env.example` for additional configuration. Never commit secrets.

### 3. Install dependencies and migrate

From `backend/`:

```bash
uv sync
uv run alembic upgrade head
```

### 4. Start the backend

```bash
uv run uvicorn app.main:app --reload --port 8000
```

### 5. Start the frontend

Open another terminal from the repository root:

```bash
cd frontend-summons
npm ci
npm run dev
```

Open `http://localhost:5173`.

---

## Testing

### Backend

```bash
cd backend
uv run pytest -q
```

### Frontend

```bash
cd frontend-summons
npm run typecheck
npm test
npm run build
```

### Recorded release results

| Test | Result |
|---|---:|
| Backend tests | 354 passed, 1 skipped |
| Additional PostgreSQL tests | 10 passed |
| Frontend tests | 12 passed |
| Frontend typecheck | Passed |
| Frontend production build | Passed |
| Fake-provider browser journeys | Passed |
| Database migration cycle | Passed |

See [TEST_REPORT.md](TEST_REPORT.md) for details.

These automated tests use mocked providers. They do not establish live provider reliability.

---

## Deployment

| Component | Platform | URL |
|---|---|---|
| Frontend | Vercel | [code-court-final.vercel.app](https://code-court-final.vercel.app) |
| Backend | Render | [code-court-api-final.onrender.com](https://code-court-api-final.onrender.com) |

PostgreSQL is required for persistent accounts and examination history. Database migrations must be applied during deployment.

The current rate-limiting implementation is process-local, so a single backend process and instance is the conservative deployment configuration.

---

## Known Limitations

- Repository analysis currently targets public GitHub repositories containing Python source code.
- Static analysis does not establish runtime behaviour.
- Question generation and answer evaluation depend on model output and available source context.
- Question selection, ranking and concept matching use heuristics rather than a complete semantic dependency graph.
- Preparation interrupted during repository analysis requires the user to reconnect the repository.
- Rate limits are not shared across backend processes.
- Database leases can temporarily block a trial after a worker crash until the lease expires.
- Live Sarvam 105B, Saaras V4, Bulbul V4 Flash, GitHub and SMTP integrations were not verified in the recorded release test report.
- Real email delivery and HTTPS deployment were also not verified in that report.

---

## Project Philosophy

Using AI to build software should not replace understanding the software itself.

Code Court gives developers a place to practise explaining their code, reasoning about its behaviour and defending their engineering decisions.

**Your code. Your defence. Your verdict.**
