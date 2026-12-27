# Code Court voice: setup and status

Backend: `cd backend && cp .env.example .env` (set `SARVAM_API_KEY`; `SARVAM_MODEL=sarvam-105b`), then
`uv sync && uv run uvicorn app.main:app --port 8000`. Tests: `uv run pytest`.
Frontend: `npm ci && npm run dev` (http://localhost:5173). Production needs HTTPS and `/api` on the same origin.

## Verified with mocks only (no real Sarvam call, no real microphone)
- 132 backend tests; TypeScript and production build.
- One Chromium mobile-width three-round trial, fake mic and mocked API: waveform draws, STT failure and
  retry, transcript edit, typed fallback, same-answer retry, completion, one TTS request per text.

## Not verified
Real Saaras/Bulbul/105B calls, speaker quality and compatibility, real recordings, Safari/Firefox,
desktop layout, permission-denied and no-mic paths, silence vs speech waveform behaviour, a real repository.

## Limitations
- Answers are capped at 29 s (Saaras REST limit is 30 s). Duration is enforced by the browser and
  Sarvam; the server enforces only size (2 MB) and type.
- Voice endpoints have no authentication or rate limit: add one before public deployment.
- UI labels stay English. The backend's sanitiser fallback sentences are English in every language.
- Browsers may block autoplay; use the Play button.
- JetBrains Mono loads from Google Fonts.
