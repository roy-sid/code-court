# Code Court frontend (The Summons)

React 18, TypeScript, Vite and Tailwind. No runtime dependencies beyond React.

## Run

Needs Node 18 or newer, and the backend running on port 8000.

```bash
# backend, from backend/ (needs SARVAM_API_KEY in backend/.env)
uv run uvicorn app.main:app --port 8000

# frontend, from frontend-summons/
npm ci
npm run dev        # http://localhost:5173
```

`npm run typecheck` checks types. `npm run build` writes `dist/`.

## Deploying

The app calls `/api/v1/...` on its own origin. Serve `dist/` behind something
that forwards `/api` to the backend. The dev and preview servers already do this
(`vite.config.ts`). The backend has no CORS setup.

## Layout

| Path | Contents |
|---|---|
| `src/api/` | Types copied from the backend schemas, and the fetch client |
| `src/trial/` | All trial state and requests (`store.ts`) |
| `src/screens/` | Landing, Courtroom, Verdict |
| `src/components/` | Shared pieces |
| `src/assets/fonts/` | Self-hosted fonts with their OFL licences |

## Behaviour worth knowing

- One request runs at a time. Responses from an abandoned trial are ignored.
- `BUSY` is retried automatically after 1, 2 and 4 seconds.
- After `EVALUATION_FAILED` or `SARVAM_UNAVAILABLE` on an answer, the backend
  has already stored that answer, so the box becomes read-only and Try again
  resends the same text.
- `NO_VALID_QUESTION` offers Try again only when the backend says `retryable`.
- A page refresh ends the trial. The API has no endpoint to restore one.
- Text only. The API has no speech routes.
