# Notes

One FastAPI process, React frontend. Without `DATABASE_URL`: no accounts, trials in memory, no history.

Tables: `trials` (JSON snapshot), `users`, `sessions`, `report_cards` (immutable `data`, mutable plan).

Trial stages: ready, busy, awaiting_answer, judged, finished. `POST /trials/{id}/prepare` adds one
question per call. A restart returns a busy trial to its last stable stage.

Scoring version 2: trial score is the unweighted mean (half up); pass needs 60 and a Critical mean
of 50; mastery is score/10 rounded, clamped 1-10. These thresholds are not calibrated.

Security: scrypt passwords, hashed session tokens, 7-day expiry, owner filters. The token is in
localStorage, so an XSS flaw would expose it. Rate limits are per process.

Trade-offs: JSON snapshots keep the change small but cannot be queried well. Saving to the database
happens during the request, so a database outage fails requests.
