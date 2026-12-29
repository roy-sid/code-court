"""Build a question bank from a public repository and save it as JSON.

  uv run python -m scripts.build_bank --repo https://github.com/o/r --count 20 --dry-run
  uv run python -m scripts.build_bank --repo https://github.com/o/r --count 20 --out bank.json

--dry-run lists the selected functions and makes no Sarvam call. The full run is
paid. Rerun with the same --out to resume an incomplete bank at the same commit.
The file contains the answer keys, so do not commit or serve it.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from app.services.analysis_service import analyse_repository
from app.services.code_context import attach_context
from app.services.function_selector import select_candidate_functions
from app.services.question_bank import (
    DIFFICULTIES,
    MAX_QUESTIONS,
    MIN_QUESTIONS,
    QUESTION_TYPES,
    build_question_bank,
)
from app.services.repository_service import fetch_github_repository
from app.services.sarvam_service import SarvamService


def save(path: Path, data: dict) -> None:
    """Replace the file in one step, so an interrupted run cannot truncate it."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def previous_questions(path: Path, repo: str, commit_sha: str, kind: str, difficulty) -> list:
    if not path.exists():
        return []
    old = json.loads(path.read_text(encoding="utf-8"))
    wanted = (repo, commit_sha, kind, difficulty)
    found = tuple(old.get(k) for k in ("repo", "commit_sha", "type", "difficulty"))
    if found != wanted:
        sys.exit(f"{path} holds a different repository, commit or setting. Use another --out.")
    return old["questions"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--count", type=int, default=20,
                        choices=range(MIN_QUESTIONS, MAX_QUESTIONS + 1), metavar="3-50")
    parser.add_argument("--type", default="mixed", choices=["mixed", *QUESTION_TYPES])
    parser.add_argument("--difficulty", choices=DIFFICULTIES)
    parser.add_argument("--out", type=Path, default=Path("bank.json"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    load_dotenv()

    files = asyncio.run(fetch_github_repository(args.repo))
    candidates = select_candidate_functions(analyse_repository(files), max(args.count, 20))
    candidates = attach_context(candidates, files)
    print(f"commit {files.commit_sha}, {len(candidates)} candidate functions")
    if args.dry_run:
        for c in candidates:
            print(f"  {c['score']:>3}  callers={c['caller_count']}  context={len(c['context']):>4}"
                  f"  {c['file_path']}:{c['line']} {c['qualified_name']}")
        return
    if not candidates:
        sys.exit("No suitable functions.")

    header = {"repo": args.repo, "commit_sha": files.commit_sha,
              "type": args.type, "difficulty": args.difficulty}
    existing = previous_questions(args.out, args.repo, files.commit_sha, args.type, args.difficulty)

    bank = build_question_bank(
        candidates, commit_sha=files.commit_sha, requested=args.count,
        service=SarvamService(), question_type=args.type, difficulty=args.difficulty,
        existing=existing,
        on_accept=lambda questions: save(args.out, {**header, "questions": questions}),
    )
    save(args.out, {**header, **bank})
    print(f"{bank['status']}: {bank['produced']}/{bank['requested']} questions"
          + (f", stopped: {bank['stop_reason']}" if bank["stop_reason"] else ""))
    print(f"calls and outcomes: {bank['stats']}")
    sys.exit(0 if bank["status"] == "ready" else 1)


if __name__ == "__main__":
    main()
