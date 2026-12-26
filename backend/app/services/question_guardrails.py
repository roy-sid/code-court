# 1. The response must be valid JSON.
# 2. All required fields must pass Pydantic validation.
# 3. Category and difficulty must use permitted values.
# 4. The evidence quote must exist exactly in the original function source.
# 5. Expected answer points cannot be empty.

import json

from pydantic import ValidationError

from app.schemas.question import Question


class QuestionValidationError(Exception):
    pass


def validate_question(
    raw: str,
    source: str,
    start_line: int,
    end_line: int,
) -> dict:
    try:
        data = json.loads(raw)
        question = Question.model_validate(data)

    except (json.JSONDecodeError, ValidationError) as exc:
        raise QuestionValidationError(
            "Generated question has an invalid JSON structure."
        ) from exc

    evidence_line = question.evidence_line

    if not start_line <= evidence_line <= end_line:
        raise QuestionValidationError(
            "Evidence line is outside the selected function."
        )

    source_lines = source.splitlines()

    # Convert the absolute source line into a function-relative index.
    relative_index = evidence_line - start_line

    if relative_index >= len(source_lines):
        raise QuestionValidationError(
            "Evidence line could not be found in the source."
        )

    evidence = source_lines[relative_index].strip()

    if not evidence:
        raise QuestionValidationError(
            "Selected evidence line is empty."
        )

    return {
        "question": question,
        "evidence": {
            "line": evidence_line,
            "quote": evidence,
        },
    }