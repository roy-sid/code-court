"""Measures how often real Sarvam calls succeed. Uses paid calls.

Run from backend/:
    uv run python -m scripts.reliability_probe --runs 10
    uv run python -m scripts.reliability_probe --runs 10 --mode json   # compare

Each run generates one question and evaluates one answer (usually 3 model calls,
at most 9). The source is this project's own code. Only counts, categories and
timings are printed.
"""

import argparse
import json
import logging
import os
import time
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

from app.services.analysis_service import analyse_python_file
from app.services.answer_evaluation_service import evaluate_answer
from app.services.code_context import attach_context
from app.services.function_selector import select_candidate_functions
from app.services.question_service import generate_question

ANSWER = "It checks its input first and raises an error if the input is not acceptable."


class Tally(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.events.append(json.loads(record.getMessage()))


def sample_functions(count: int) -> list[dict]:
    path = Path("app/services/repository_service.py")
    analysis = {"files": [analyse_python_file(str(path), path.read_text(encoding="utf-8"))]}
    files = {str(path): path.read_text(encoding="utf-8")}
    return attach_context(select_candidate_functions(analysis, count), files)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--mode", choices=("schema", "json"), default="schema")
    args = parser.parse_args()
    load_dotenv()
    os.environ["SARVAM_STRUCTURED_OUTPUT"] = "on" if args.mode == "schema" else "off"

    logger = logging.getLogger("codecourt")
    tally = Tally()
    logger.handlers = [tally]
    functions = sample_functions(5)
    outcomes: Counter = Counter()
    seconds: dict[str, list[float]] = {"question": [], "evaluation": []}

    for run in range(args.runs):
        function = functions[run % len(functions)]
        started = time.monotonic()
        try:
            question = generate_question(function["file_path"], function)
        except Exception as exc:
            name = f"question failed: {getattr(exc, 'category', type(exc).__name__)}"
            outcomes[name] += 1
            print(f"run {run + 1}: {name}")
            continue
        seconds["question"].append(time.monotonic() - started)
        outcomes["question ok"] += 1

        started = time.monotonic()
        try:
            evaluate_answer(
                question=question["question"]["question"],
                file_path=function["file_path"], function_name=function["name"],
                start_line=function["line"], end_line=function["end_line"],
                function_source=function["source"],
                expected_points=question["expected_points"], candidate_answer=ANSWER,
            )
        except Exception as exc:
            name = f"evaluation failed: {getattr(exc, 'category', type(exc).__name__)}"
        else:
            name = "evaluation ok"
            seconds["evaluation"].append(time.monotonic() - started)
        outcomes[name] += 1
        print(f"run {run + 1}: {name}")

    calls = [e for e in tally.events if e["event"] == "model_call"]
    print(f"\nmode={args.mode} runs={args.runs} model_calls={len(calls)}")
    for name, count in sorted(outcomes.items()):
        print(f"  {name}: {count}")
    for stage, values in seconds.items():
        if values:
            print(f"  median {stage} seconds: {sorted(values)[len(values) // 2]:.1f}")
    problems = Counter(
        (e["event"], e.get("model_stage"), e.get("error_category") or e.get("failure_category"))
        for e in tally.events
        if e["event"] != "model_call" and e["event"] != "state_transition"
        or e.get("error_category")
    )
    for (event, stage, category), count in sorted(problems.items(), key=str):
        print(f"  {event} {stage or ''} {category or ''}: {count}")


if __name__ == "__main__":
    main()
