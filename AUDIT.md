# Audit of code-court-final (source review by the same assistant that wrote it, so not independent)
Areas read closely: trial locking and commit path, store, create-trial route, auth, plan states.
Other files were not re-reviewed.

| Severity | Fixed |
|---|---|
| High | Lease had no owner: a stale worker could overwrite or release another's lease (migration 0007) |
| High | Card was saved before the last result was set, losing final-round missed concepts |
| High | Card and final trial state were not committed together |
| High | Cache refresh ran without the lock and could replace state mid-request |
| High | A database error after locking left a trial stuck BUSY in that process |
| High | SMTP STARTTLS did not verify the server certificate |
| Medium | Pending plans first read after the deadline never became missed |
| Medium | Analysis errors left jobs in "analysing" |
| Medium | Email errors unhandled; incomplete SMTP config accepted registrations |
| Medium | Two requests could both set a deadline; a cancelled bank could still be examined |

Existing report cards created by the earlier build keep "unknown" final-round concepts.

## Remaining
- Rate limits and the 50-trial cap are per process; login limit is per email only (no per-IP limit,
  so reset or registration mail can be triggered for many addresses).
- Registration reveals whether an email is taken.
- A process killed during analysis leaves its job row "analysing".
- A lost lease after grading discards that grading (the answer is kept; retry calls the model again).
- A crashed process blocks its trial for up to 3 minutes; there is no lease heartbeat.
- Database calls in the async create route block the event loop briefly.
