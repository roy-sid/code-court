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

- **One backend process only.** Run `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`,
  one instance, no autoscaling. Trials live in memory.
- A restart, redeploy or sleeping free-tier instance loses all trials and results.
  A page refresh loses the current trial.
- Serve over HTTPS (browsers block the microphone otherwise), with `/api` on the same
  origin as the frontend. There is no CORS setup.
- Set the proxy timeout to at least 120 seconds.
- Set `SARVAM_API_KEY` in the host's secret settings. Never put it in the frontend.
- GitHub requests are unauthenticated: 60 per hour per server IP, about 30 new trials.
  On hosts with a shared outbound IP that quota may already be used up.
- There is no login or rate limit. Anyone with the URL can spend your Sarvam credits.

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
