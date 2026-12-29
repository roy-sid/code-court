# Phase 2: question bank

Built on Phase 1. **Verified with fake models and mocked GitHub only.** No real Sarvam call and no
successful real GitHub download has been made with this code.

## What is new

| Requirement | Implementation |
|---|---|
| Commit SHA | The branch is resolved to a SHA and that SHA's zip is downloaded. Kept on the trial, returned by `POST /trials` as `commit_sha`, and written to bank files |
| Code context | `services/code_context.py`: decorators, class header, fields used, imports and module values used, up to 3 callers. 2,500 characters at most. Sent to generation, review and grading |
| Selection | Knows class methods (`Cart.total`); skips nested functions, tests, docs, examples, benchmarks, migrations, vendored and generated files, `setup.py`, `conftest.py`; caps the branch score; spreads picks across files |
| Bounded generation | `services/question_bank.py`: 3 to 50 questions; reviewer reasons fed into the next attempt |
| Taxonomy and answers | Type, difficulty, importance, why it matters, expected points with quoted evidence, reference answer |
| Dedup and ranking | Word overlap or identical evidence within one function; fixed sort order |

Also: analysis no longer re-splits the file for every function (about 9 s of 15 s on a 100-file
sample, profiled).

## Limits of a bank build

| Limit | Value |
|---|---|
| Model calls per run | 4 per requested question, never above 200 |
| Time per run | 30 minutes |
| Calls / time per attempt | 6 / 90 s |
| Questions per function | 3 (so 50 questions need at least 17 functions) |
| Failed attempts per function | 3 |
| Provider failures in a row | 3; a key or credit error stops at once |

A short bank says `"status": "incomplete"` with `shortfall` and `stop_reason`
(`candidates_exhausted`, `call_limit`, `deadline`, `provider_unavailable`,
`provider_misconfigured`).

## Decisions

- Context is never evidence. Points must cite lines in the function, because that is all the
  candidate sees.
- Types: `edge_case` and `failure` are code implementation; `tradeoff` is engineering decision.
  `mixed` aims for 2:1, which is a target and not a guarantee.
- Importance is a rule, not a model opinion: hard is advanced; two or more callers, or a failure
  question, is critical; the rest are important.
- The reference answer is the reviewed points joined together. It adds no unreviewed claim, but
  it is terse. "Why it matters" is likewise a fixed sentence.
- `medium` is what the spec calls Intermediate.
- The bank is a command, not an API. A large build outlasts an HTTP request and needs the job
  table from Phase 3.

## Use

```bash
cd backend
# free: no Sarvam calls
uv run python -m scripts.build_bank --repo https://github.com/OWNER/REPO --count 20 --dry-run
# paid
uv run python -m scripts.build_bank --repo https://github.com/OWNER/REPO --count 20 --out bank.json
```

Exit code 0 means complete, 1 incomplete. Rerun with the same `--out` to resume at the same
commit. Start with `--count 5`. `bank*.json` holds answer keys and is in `.gitignore`.

## Integration

Copy over your Phase 1 branch. No new dependency, environment variable or database migration.
The three existing endpoints keep their shape apart from the added `commit_sha`.

- Each new trial now makes 3 GitHub requests instead of 2, so without `GITHUB_TOKEN` the limit is
  about 20 trials an hour per server IP. Set the token.
- Live trials use the new selection and context, so they will pick different functions.

## Files

New: `services/code_context.py`, `services/question_bank.py`, `scripts/build_bank.py`,
`tests/test_phase2.py`.

Changed: `services/repository_service.py`, `analysis_service.py`, `function_selector.py`,
`question_service.py`, `output_schemas.py`, `answer_evaluation_service.py`, `trial_service.py`,
`api/routes.py`, `schemas/trial.py`, `scripts/reliability_probe.py`,
`tests/test_repository_service.py` (expects the extra GitHub request),
`frontend-summons/src/api/types.ts`, `.gitignore`, `README.md`.

## Limitations and outstanding

- Live trials still ask 3 questions generated one at a time; they do not read a bank.
- Nothing survives a restart except bank files.
- The plan's Phase 2 target, 20 validated questions from a mid-size repository, is **not yet
  demonstrated**. Question quality is unmeasured.
- Callers are matched by name and only when unambiguous, so some are missed.
- Duplicate detection is lexical: paraphrases can pass, and two different questions citing the
  same lines are treated as one.
- Extraction still stops at 100 Python files.
- The grader now sees context, which can change scores. Compare on real answers.
