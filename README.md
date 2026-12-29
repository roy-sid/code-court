# Code Court

Voice-first code examination: FastAPI backend (`backend/`) and React frontend (`frontend-summons/`).

## Run locally

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and Node 18+. Use two terminals.

```bash
# Terminal 1
cd backend
cp .env.example .env          # Windows: copy .env.example .env
# open .env and put your key after SARVAM_API_KEY=
uv sync
uv run python -m scripts.live_check    # real Sarvam calls; all lines should say PASS
uv run uvicorn app.main:app --port 8000

# Terminal 2
cd frontend-summons
npm ci
npm run dev                   # open http://localhost:5173
```

## Test (no key needed)

```bash
cd backend && uv run pytest -q
cd frontend-summons && npm run typecheck && npm test && npm run build
```

Optional browser test (fake Sarvam, GitHub and microphone). It needs Python Playwright
(`pip install playwright && playwright install chromium`) and ports 8000 and 4173 free:

```bash
cd backend && uv run python ../e2e/fake_server.py               # terminal 1
cd frontend-summons && npm run build && npx vite preview        # terminal 2
python e2e/browser_test.py http://localhost:4173                # terminal 3
```

## Deploy: rules that matter

- Run one backend process (`--workers 1`, one instance): active trials are cached and locked in
  that process, and rate limits are counted there.
- Set `DATABASE_URL` (PostgreSQL) and run `cd backend && uv run alembic upgrade head` before each
  deploy. This turns on accounts, saved trials, report cards and history.
- **Without `DATABASE_URL`** there is no login and no rate limit, a restart loses all trials, and
  anyone with the URL can spend your Sarvam credits.
- With a database, trials survive a restart. A page refresh restores the current trial in the same
  browser (not unsent typed text or recordings). Trials expire after 2 hours without activity.
- Rate limits: 5 sign-in attempts per email and 120 signed-in requests per user, per minute.
- Serve over HTTPS, with `/api` on the frontend's origin. Proxy timeout at least 120 seconds.
- Keep `SARVAM_API_KEY` and `DATABASE_URL` in the host's secret settings.
- Without `GITHUB_TOKEN`, GitHub allows 60 requests per hour per server IP.

Browser journey (needs a throwaway database): set `DATABASE_URL`, migrate, then from `backend` run
`uv run python ../e2e/fake_server.py`, start the preview, and run `python e2e/journey_test.py`.

See `PHASE1_CHANGES.md` for `SARVAM_STRUCTURED_OUTPUT` and the reliability probe, and
`docs/NEXT_RELEASE_PLAN.md` for what comes next.

`PHASE2_CHANGES.md` describes the question bank command (`scripts.build_bank`).

## Request limits

| Operation | Most model calls (= HTTP requests) | Deadline | Usual calls |
|---|---|---|---|
| One question | 6 | 90 s | 2 |
| One answer | 3 | 60 s | 1 |
| Three rounds without pressing Try again | 27 | | 9 |

A single call times out after 45 s. Each Try again is a new request with a new budget.
Speech is separate: usually 3 transcriptions and 6 syntheses per trial; the Sarvam SDK may
retry each up to 2 more times. Recordings are limited to 29 s and 2 MB, typed answers to
4,000 characters.

## Other limits

- The answer-key review is done by a model. It is a filter, not proof that a question is correct.
  Checking a line number does not prove the line supports the claim.
- A repository with only 3 or 4 suitable functions can become unfinishable if the reviewer
  rejects some of them. Use one with 6 or more for demos.
- An abandoned trial keeps one of the 50 slots for 2 hours.
- The deadline is checked between calls and applied as the network timeout of each call.

## Accounts and database (this release)
Set `DATABASE_URL` for the backend, then:

    cd backend && uv sync && uv run alembic upgrade head

Run the migration before each deploy. See IMPLEMENTATION_STATUS.md for what is incomplete.

## Password reset
Set `APP_URL` and `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` (STARTTLS).

## Sessions
Cookies are Secure by default: serve over HTTPS with /api on the same origin. Run `alembic upgrade head` (0005).

## Live checks
`cd backend && uv run python scripts/verify_live.py <repo_url>` (set GITHUB_TOKEN and SARVAM_API_KEY; voice checks cost credits).
Setting SMTP_HOST also turns on email verification.
