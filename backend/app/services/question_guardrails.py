# Deterministic structural validation for generated questions:
# 1. Response must be valid JSON and pass Pydantic schema validation.
# 2. Category, difficulty, question length, and expected point IDs must be valid.
# 3. Evidence line and all expected-point supporting lines must exist inside the function.
# 4. Referenced lines must not be blank, comment-only, or structurally meaningless
#    (standalone try:, else:, elif:, or bracket-only lines).
#
# Note: Line existence and structural filtering do not prove semantic correctness.

import json
import re

from pydantic import ValidationError

from app.schemas.question import Question
from app.services.source_lines import docstring_only_lines, split_source_lines

_STANDALONE_KEYWORD_RE = re.compile(r"^(?:(?:try|else|elif|finally)\s*:|pass|\.\.\.)$")
_BRACKET_ONLY_RE = re.compile(r"^[\[\]{}(),;\s]+$")


class QuestionValidationError(Exception):
    """code is a safe category for logs; the message may quote model output."""

    def __init__(self, message: str, *, code: str = "invalid_line") -> None:
        super().__init__(message)
        self.code = code


class MalformedQuestionError(QuestionValidationError):
    """The output is not JSON at all, so the question itself was never judged."""


def _get_validated_source_line(
    line_number: int,
    source_lines: list[str],
    start_line: int,
    end_line: int,
    label: str,
) -> str:
    if not start_line <= line_number <= end_line:
        raise QuestionValidationError(
            f"{label} {line_number} is outside the selected function."
        )

    # Convert the absolute source line into a function-relative index.
    relative_index = line_number - start_line

    if relative_index < 0 or relative_index >= len(source_lines):
        raise QuestionValidationError(
            f"{label} {line_number} could not be found in the source."
        )

    stripped = source_lines[relative_index].strip()

    if not stripped:
        raise QuestionValidationError(
            f"{label} {line_number} is blank."
        )

    if stripped.startswith("#"):
        raise QuestionValidationError(
            f"{label} {line_number} is comment-only."
        )

    code_part = stripped.split("#", 1)[0].strip()

    if not code_part:
        raise QuestionValidationError(
            f"{label} {line_number} is comment-only."
        )

    if _STANDALONE_KEYWORD_RE.match(code_part):
        raise QuestionValidationError(
            f"{label} {line_number} is structurally meaningless ({code_part})."
        )

    if _BRACKET_ONLY_RE.match(code_part):
        raise QuestionValidationError(
            f"{label} {line_number} is bracket-only."
        )

    return stripped


def validate_question(
    raw: str,
    source: str,
    start_line: int,
    end_line: int,
) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MalformedQuestionError(
            "Generated question is not valid JSON.", code="invalid_json"
        ) from exc
    # Sarvam may include this metadata field in its response.
    # It is not part of the question schema.
    if isinstance(data, dict):
        data.pop("previous_generation_id", None)
    try:
        question = Question.model_validate(data)
    except ValidationError as exc:
        raise QuestionValidationError(
            f"Generated question failed schema validation: {exc}",
            # Only our own field names and pydantic's error types.
            code=",".join(sorted({
                f"{e['loc'][0] if e['loc'] and e['loc'][0] in Question.model_fields else 'other'}"
                f":{e['type']}"
                for e in exc.errors()
            })),
        ) from exc

    source_lines = split_source_lines(source)
    docstring_lines = docstring_only_lines(source)

    cited = [question.evidence_line] + [n for p in question.expected_points for n in p.lines]
    for line_number in cited:
        if line_number - start_line + 1 in docstring_lines:
            raise QuestionValidationError(f"Line {line_number} is docstring-only.")

    evidence = _get_validated_source_line(
        question.evidence_line,
        source_lines,
        start_line,
        end_line,
        label="Evidence line",
    )

    for point in question.expected_points:
        if not point.lines:
            raise QuestionValidationError(
                f"Expected point {point.id} has no supporting lines."
            )

        for line_number in point.lines:
            _get_validated_source_line(
                line_number,
                source_lines,
                start_line,
                end_line,
                label=f"Supporting line for point {point.id}",
            )

    return {
        "question": question,
        "evidence": {
            "line": question.evidence_line,
            "quote": evidence,
        },
    }
