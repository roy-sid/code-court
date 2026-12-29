# Test report (release)
| Command | Result |
|---|---|
| `cd backend && uv run pytest -q` | 354 passed, 1 skipped (the PostgreSQL race test) |
| `TEST_DATABASE_URL=<throwaway postgres> uv run pytest -q tests/test_audit.py tests/test_auth.py tests/test_persistence.py tests/test_report_card_flow.py tests/test_concurrency.py` | 10 passed, including spawned-process races |
| `alembic upgrade head`, `downgrade base`, `upgrade head`, `check` | succeeded, 0001-0007 |
| frontend typecheck / test / build | passed / 12 passed / succeeded |
| `e2e/journey_test.py`, `e2e/browser_test.py` (fake providers) | all printed checks passed |

Not run: live Sarvam, Saaras, Bulbul, SMTP; HTTPS deployment. Live GitHub was last tried on the previous
build and failed with a rate limit (403).
No dedicated test: cache-refresh race, lock release on database error, atomic card rollback,
TLS verification, double deadline, cancel-then-question.
