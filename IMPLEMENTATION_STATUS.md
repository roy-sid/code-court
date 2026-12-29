> Latest changes and open limitations: see AUDIT.md.

# Implementation status

This is NOT the complete requested release.

"Tested" means automated tests with mocked providers. Nothing here is live-verified with Sarvam,
Saaras, Bulbul or GitHub. The main text journey has been run in headless Chromium.

| Area | Status | Source / tests |
|---|---|---|
| Commit SHA on report | Implemented, not specifically tested | `routes.py`, `trial_store.py` |
| Richer repository analysis and source selection | Partial: Phase 2 behaviour, candidate cap now 60 | `function_selector.py` |
| Bank prepared before exam, progress | Partial: tested backend, progress UI untested | `trial_service.py`, `test_reliability.py` |
| Count 3-50 | Implemented: up to 3 questions per function, shortfall reported; selector capped at 200 functions | `trial_service.py`, `test_release.py` |
| Difficulty, type | Implemented and enforced after generation; difficulty mismatch tested, type mismatch not | `trial_service.py`, `test_quality.py` |
| Importance | Partial: purpose keywords, route decorators, call sites, use by essential code; branch count ignored. Name matching, not a real dependency graph; reasons not shown in UI | `function_selector.py`, `test_release.py` |
| Ranking, duplicates, replenishment | Partial: importance then file spread (Standard mode still reorders by difficulty); same-function questions rejected on shared evidence lines or wording; no true semantic or cross-function concept matching | `trial_service.py` |
| Standard, Shuffle, Third Degree | Implemented; only Third Degree count tested | `test_config.py` |
| Reference answers, evidence | Partial: points with lines, optional accepted wordings and "why"; no misconceptions; live grading accuracy unmeasured | `question.py`, `test_quality.py` |
| Python scoring, pass 60, Critical mean 50 | Implemented and tested | `report_service.py`, `test_report.py` |
| Report cards | Partial: category and importance averages, per-function scores, strengths and weaknesses from evaluations; topics are file/function names, not concepts | `report_service.py` |
| Study plan, 24/48 h deadline | Implemented, tested for set and ownership; expiry untested | `cases.py`, `test_auth.py` |
| Retrial | Implemented: weak functions first, earlier question and missed points sent to the model, near-copy wording rejected. Full retrial browser-tested with a fake model | `trial_service.py`, `journey_test.py` |
| Comparison | Partial: previous score when settings match; untested | `cases.py` |
| Dashboard | Partial: stats, list, pagination; no trend chart or repository grouping | `CaseFiles.tsx` |
| Accounts, ownership | Implemented and tested; no password reset | `auth.py`, `test_auth.py` |
| PostgreSQL, migrations | Implemented and tested; trial state is a JSON snapshot, not normalised tables | `trial_store.py` |
| Resume after restart | Implemented: refresh restores question, grading in progress or verdict. Unsent text and recordings are lost | `store.ts`, `journey_test.py` |
| Explicit preparation/trial/accountability state machines | Partial: not as specified | |
| Rate limiting | Partial: login 5/min/email, signed-in requests 120/min/user, in memory; untested | `auth.py` |
| Court Guide | Implemented, not tested | `CourtGuide.tsx` |
| Voice | Existing code; now requires sign-in when accounts are on | `voice.py` |
| Browser end-to-end tests | Implemented with fake providers: text journey and voice (fake microphone) | `journey_test.py`, `browser_test.py` |

Security notes: expired sessions are purged at sign-in and the client signs out on a 401 (untested). The token stays in localStorage; registration reveals whether an email exists; repeated wrong logins can lock an email for a minute.

## Password reset
Implemented, backend tested: hashed single-use 30-minute tokens, session invalidation, generic reply,
3 requests per email per minute. Needs SMTP_* and APP_URL; real email delivery and the reset screens are
not tested. Without SMTP_HOST no email is sent.

## Requested but NOT implemented in this version
Preparation job with persisted stages and cancel; accountability "Retest Due" state machine; HttpOnly
cookies and CSRF; email verification; concept-level weaknesses and comparison; database concurrency
control (run ONE worker); new live verification scripts for GitHub, Saaras and Bulbul.

# V5 (supersedes conflicting lines above)
Implemented:
- HttpOnly, SameSite=Lax, Secure session cookie; custom-header CSRF check on unsafe methods; no token
  in responses or localStorage. Existing sessions must sign in again. Tested.
- Database lease per trial, so workers cannot change one trial at once; cached trials refresh from the
  database. Lease lasts 3 minutes, so a crashed worker blocks that trial until then. Rate limits are
  still per process. Tested with two managers in one process, not two real server processes.
- Preparation cancel (server endpoint, sent when the user resets). Cross-manager cancel tested; the
  browser path is not asserted.
- Plan states Pending, Active, Retest due (24 h after the deadline), Deadline missed, stored and
  forward-only; completion is derived from a linked retrial. Expiry transitions are NOT tested.
- Retrials send missed expected points to the model. Not tested specifically.
Not implemented: email verification; persisted Analysing/Validating/Ranking stages or a separate
preparation job; concept-level comparison between trials; live verification scripts for GitHub, Saaras, Bulbul.

# Final (supersedes conflicting lines above)
Implemented:
- Email verification, only when SMTP_HOST is set; 24 h single-use hashed link; existing accounts count
  as verified. Backend tested; screens and real delivery not tested.
- Preparation job rows with analysing, generating, validating, ranking, ready, failed, cancelled and
  insufficient. Restart during generation resumes without regenerating (tested). A restart during
  analysis is NOT resumed: the user connects the repository again. No job list in the UI. "Validating"
  covers only final commit checks; model review happens inside "generating".
- Concept tracking: missed expected points are matched to retrial points by shared source lines:
  improved, still weak, or not retested. Generic lines can give false matches; no meaning-based matching.
- `backend/scripts/verify_live.py` for GitHub, Bulbul and Saaras (WAV round trip).
Not live-verified: Bulbul, Saaras, Sarvam, GitHub, SMTP, HTTPS deployment, two server processes.
