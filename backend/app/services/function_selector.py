import ast
import re
from typing import Any

from app.services.source_lines import split_source_lines


EXCLUDED_PATH_PARTS = {
    "tests", "test", "testing",
    "docs", "doc", "examples", "example", "benchmarks",
    "migrations", "vendor", "third_party",
    "__pycache__", "site-packages",
}
EXCLUDED_FILES = {"__init__.py", "setup.py", "conftest.py"}
# Branch points beyond this add nothing, so that sheer length does not win.
MAX_BRANCH_SCORE = 12
# One large module should not supply every question while others are unused.
MAX_PER_FILE = 3

COMPLEXITY_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.Assert,
    ast.Raise,
    ast.BoolOp,
    ast.Match,
)


def score_function(function: dict[str, Any]) -> int:
    source = function.get("source")

    if not source:
        return 0

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return 0

    score = 0

    for node in ast.walk(tree):
        if isinstance(node, COMPLEXITY_NODES):
            score += 2

    score = min(score, MAX_BRANCH_SCORE)

    if len(function.get("returns", [])) > 1:
        score += 2

    if function.get("calls"):
        score += 1

    if function.get("argument_annotations"):
        score += 1

    if function.get("docstring"):
        score += 1

    return score


def select_candidate_functions(
    analysis: dict[str, Any],
    limit: int = 10,
) -> list[dict[str, Any]]:
    candidates = []

    for file in analysis.get("files", []):
        file_path = file["file_path"]
        path_parts = file_path.lower().split("/")

        if any(part in EXCLUDED_PATH_PARTS for part in path_parts):
            continue

        name = file_path.split("/")[-1].lower()
        if (name in EXCLUDED_FILES or name.startswith("test_")
                or name.endswith(("_test.py", "_pb2.py"))):
            continue

        for function in file.get("functions", []):
            # A nested function cannot be understood without its enclosing one.
            if function.get("is_nested"):
                continue

            source = function.get("source", "")
            line_count = len(split_source_lines(source))

            if line_count < 4:
                continue

            score = score_function(function)

            if score == 0:
                continue

            candidates.append({
                **function,
                "file_path": file_path,
                "score": score,
            })

    candidates.sort(
        key=lambda item: (
            -item["score"],
            item["file_path"],
            item["line"],
        )
    )

    per_file: dict[str, int] = {}
    spread, overflow = [], []
    for candidate in candidates:
        path = candidate["file_path"]
        per_file[path] = per_file.get(path, 0) + 1
        (spread if per_file[path] <= MAX_PER_FILE else overflow).append(candidate)

    return (spread + overflow)[:limit]

SIGNALS = (
    ("security", 6, r"auth|passw|token|permission|login|session|secur|crypt|verif|owner|sanitiz"),
    ("data or state", 4, r"save|commit|delete|insert|update|transact|state|status|transition|submit|score|evaluat|payment|order"),
    ("external service", 2, r"requests\.|httpx|fetch|\.execute\(|client\."),
)


def assign_importance(candidates: list[dict], files: dict[str, str]) -> list[dict]:
    """Rank by what a function is for and what depends on it. Branch count is ignored."""
    calls = {c["name"]: re.compile(rf"(?<!def )\b{re.escape(c['name'])}\(") for c in candidates}
    for c in candidates:
        # Comments and docstrings must not raise importance.
        code = re.sub(r'(?s)""".*?"""|\'\'\'.*?\'\'\'|#[^\n]*', "", c.get("source", ""))
        text = f"{c.get('file_path', '')} {c['name']}\n{code}".lower()
        reasons = [(label, points) for label, points, pattern in SIGNALS if re.search(pattern, text)]
        route = rf"@\w+\.(get|post|put|patch|delete)\([^\n]*\n(\s*@[^\n]*\n)*\s*(async )?def {re.escape(c['name'])}\("
        if any(re.search(route, body) for body in files.values()):
            reasons.append(("request entry point", 4))
        uses = sum(len(calls[c["name"]].findall(body)) for body in files.values())
        if uses:
            reasons.append((f"{uses} call sites", min(uses, 4)))
        c["why_important"] = [label for label, _ in reasons]
        c["utility"] = sum(points for _, points in reasons)
        if re.search(r"(^|[/_])(utils?|helpers?|format\w*)([/_.]|$)", c.get("file_path", "").lower()):
            c["utility"] -= 2
    # What essential functions depend on matters too.
    essential = [c for c in candidates if c["utility"] >= 8]
    for c in candidates:
        if any(e is not c and calls[c["name"]].search(e.get("source", "")) for e in essential):
            c["utility"] += 3
            c["why_important"].append("used by essential code")
    for c in candidates:
        c["importance"] = ("critical" if c["utility"] >= 6
                           else "important" if c["utility"] >= 2 else "advanced")
    # Best first, then spread across files among equals.
    ranked = sorted(candidates, key=lambda c: -c["utility"])
    seen: dict[str, int] = {}
    turn = []
    for c in ranked:
        seen[c.get("file_path", "")] = seen.get(c.get("file_path", ""), 0) + 1
        turn.append(seen[c.get("file_path", "")])
    order = {"critical": 0, "important": 1, "advanced": 2}
    return [c for _, c in sorted(zip(turn, ranked), key=lambda x: (order[x[1]["importance"]], x[0]))]
