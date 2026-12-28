import ast
from typing import Any

from app.services.source_lines import split_source_lines


EXCLUDED_PATH_PARTS = {
    "tests",
    "test",
    "__pycache__",
    "site-packages",
}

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

        if file_path.split("/")[-1].startswith("test_"):
            continue

        if file_path.split("/")[-1] == "__init__.py":
            continue

        for function in file.get("functions", []):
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

    return candidates[:limit]