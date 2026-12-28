# Code Court voice: setup and status

Backend: `cd backend && cp .env.example .env` (set `SARVAM_API_KEY`; `SARVAM_MODEL=sarvam-105b`), then
`uv sync && uv run uvicorn app.main:app --port 8000`. Tests: `uv run pytest`.
Frontend: `npm ci && npm run dev` (http://localhost:5173). Production needs HTTPS and `/api` on the same origin.

## Verified with fakes only (no real Sarvam call, no real microphone)
- Backend and store tests (`uv run pytest`, `npm test`), type check and production build.
- `e2e/browser_test.py` in Chromium at mobile width: three rounds with a fake microphone, lost
  question and verdict responses, transcription and audio failures, denied permission, no
  recording support, empty recording.

## Not verified
Real Saaras, Bulbul and 105B calls (run `backend/scripts/live_check.py`), a real microphone,
Safari, Firefox, phone hardware, desktop layout. The recorder sends WebM, MP4 or OGG;
Saaras documents all three.

## Limitations
- Answers are capped at 29 s (Saaras REST limit is 30 s). Duration is enforced by the browser and
  Sarvam; the server enforces only size (2 MB) and type.
- Voice endpoints have no authentication or rate limit: add one before public deployment.
- UI labels stay English. The backend's sanitiser fallback sentences are English in every language.
- Browsers may block autoplay; use the Play button.
- JetBrains Mono loads from Google Fonts.
