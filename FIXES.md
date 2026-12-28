# Reliability fixes: release candidate

## Results (clean extraction of the ZIP)

| Check | Result |
|---|---|
| Backend `uv run pytest -q` | 255 passed, 1 deprecation warning (164 before) |
| `uvicorn --reload`, `/health`, route list | healthy, 6 routes, no traceback |
| Frontend `npm run typecheck`, `npm run build` | passed |
| Frontend `npm test` | 10 passed |
| `e2e/browser_test.py` (Chromium, mobile width, fake mic, Sarvam and GitHub faked) | all 8 scenarios passed |
| Real GitHub | Only the rate-limit reply was seen; no repository was downloaded |
| Real Sarvam (105B, Saaras, Bulbul) | **Not run**: no key and no access from the test machine |

Not tested: real microphone, audible playback, Safari, Firefox, a physical phone, desktop layout,
a real hosted deployment.

## B1-B14

Tests are in `backend/tests/test_reliability.py` unless stated.

| | Fix | Regression test |
|---|---|---|
| B1 | An unanswered question is returned again; frontend retries `BUSY` for about 90 s | `test_b1_*`, `tests/store.test.ts` |
| B2 | Typed provider, configuration and output errors; only merit rejections use up a candidate | `test_b2_*` |
| B3 | Any malformed review gets one repair; still bad means the candidate is kept (dropped after 2 such requests) | `test_b3_*` |
| B4 | Public verdict stored per round and replayed for the same question and answer | `test_b4_*`, `test_three_distinct_rounds_final_recovery_and_no_fourth`, browser test |
| B5 | Reviewer must judge answerability, then each point; reason written before the decision | `test_b5_*`, `test_b3_b5_*` |
| B6 | Fewer than 3 eligible functions: `NOT_ENOUGH_FUNCTIONS`, no trial created | `test_b6_minimum_candidates` |
| B7 | Shared budget (6 and 3 calls), deadlines (90 s, 60 s), SDK chat retries off | `test_b7_*` |
| B8 | Repair: missing/extra fields, point ID errors, blank text, empty or truncated output. Reject: bad JSON, wrong types, bad status, bad line reference | `test_b8_repair_policy`, existing evaluation tests |
| B9 | GitHub 403/429/5xx/network are classified; `httpx` is a runtime dependency | `test_b9_github_errors` |
| B10 | Whole question step is validated before commit; stage and lock always restored | `test_b10_*` |
| B11 | One line splitter; docstring, `pass`, `finally:` lines and repeated point text rejected | `test_b11_*` |
| B12 | 4,000-character limit with `ANSWER_TOO_LONG` | `test_b12_answer_length` |
| B13 | Header already had Start over once a trial existed; added it for repository loading | `tests/store.test.ts`, browser test |
| B14 | JSON logs with request and trial IDs; no answers, rubrics, keys or model text | `test_b14_*` |

Also: mismatched candidate metadata is rejected, the candidate's answer is delimited as untrusted
data, and Try again resends the exact answer last sent.

## Behaviour changes

Existing tests that asserted the old behaviour were updated: provider failures no longer fall back
to another candidate, repeat requests replay instead of returning 409, invalid review JSON or types
get one repair, and a twice-truncated evaluation is `EVALUATION_FAILED` rather than "unavailable".
A single model call now times out after 45 s (was 60 s) so a retry fits inside the deadline.

## Remaining risks

See "Deploy" and "Other limits" in `README.md`. `npm audit` reports 2 advisories in the Vite
development server tooling, present before this work; production dependencies report none.
