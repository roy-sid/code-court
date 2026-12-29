# Phase 1: question and grading reliability

Verified with fake models and a mocked network only. **No real Sarvam call has been made.**

## What changed

- Sarvam is asked for a strict JSON schema per stage. Backend validators are unchanged in
  what they accept and still check every reply.
- A schema refused with HTTP 400/422 is retried once in plain JSON mode. After two refusals in a
  row for the same schema, it is no longer sent until the process restarts.
- After a reply is truncated or empty, the next attempt turns reasoning off. If Sarvam refuses
  that setting, the normal one is used.
- An unreadable generator reply no longer drops the function at once (two strikes), and "Try
  again" moves to different code. When none is left the error says so and offers no retry.
- Every invalid grading reply gets exactly one repair, through the same validator.
- Logs add model, finish reason, completion tokens, output mode and reasoning effort.
- Frontend: after a grading call or time limit, the saved answer can no longer be edited into a
  `WRONG_STAGE` error; those codes have their own headlines.

## Behaviour changes to existing tests

Tests that expected no repair for bad JSON, status or line references, and immediate rejection
for formatting faults, were updated to the policy above.

## New setting and scripts

`SARVAM_STRUCTURED_OUTPUT=on|off` (default `on`; `off` restores plain JSON mode).

```bash
cd backend
uv run python -m scripts.live_check                              # must end with all PASS
uv run python -m scripts.reliability_probe --runs 10             # schema mode, paid calls
uv run python -m scripts.reliability_probe --runs 10 --mode json # to compare
```

No database migration and no new dependency. Still one worker process.
