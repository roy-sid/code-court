"""Strict output schemas sent to the model, and conversion back to our format.

Point lists are sent as objects keyed by point ID. With every key required and
no others allowed, a conforming reply cannot omit, repeat or invent a point.
Only core JSON Schema keywords are used, because Sarvam does not document which
others its strict mode accepts. These schemas guide the model; the existing
Pydantic and line validators remain the only thing that accepts a reply.
"""

import json
import re

from app.services.llm import ResponseSchema
from app.services.source_lines import docstring_only_lines, split_source_lines

# Above this many lines the list of allowed line numbers is left out.
MAX_LINE_ENUM = 200
_POINT_ID = re.compile(r"^p\d+$")
_STRING = {"type": "string"}


def _object(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _array(items: dict) -> dict:
    return {"type": "array", "items": items}


def _enum(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}


def _line_number(source: str, start_line: int, *, substantive: bool) -> dict:
    lines = split_source_lines(source)
    skip = docstring_only_lines(source) if substantive else set()
    allowed = []
    for index, line in enumerate(lines, 1):
        code = line.split("#", 1)[0].strip()
        if substantive and (
            index in skip or not code or re.fullmatch(
                r"(?:try|else|elif|finally)\s*:|pass|\.\.\.|[\[\]{}(),;\s]+", code
            )
        ):
            continue
        allowed.append(start_line + index - 1)
    if not allowed or len(allowed) > MAX_LINE_ENUM:
        return {"type": "integer"}
    return {"type": "integer", "enum": allowed}


def _note(field: str, example: str) -> str:
    return (
        f'OUTPUT SHAPE: "{field}" is a JSON object keyed by point ID, not a list: '
        f"{example}. This replaces the list example above."
    )


def question_schema(
    source: str,
    start_line: int,
    *,
    categories: tuple[str, ...] | None = None,
    difficulty: str | None = None,
) -> ResponseSchema:
    line = _line_number(source, start_line, substantive=True)
    point = _object({"text": _STRING, "lines": _array(line), "accept": _STRING, "why": _STRING})
    return ResponseSchema(
        name="exam_question",
        schema=_object({
            "question": _STRING,
            "category": _enum(*(categories or ("edge_case", "failure", "tradeoff"))),
            "difficulty": _enum(*((difficulty,) if difficulty else ("easy", "medium", "hard"))),
            "evidence_line": line,
            "expected_points": _object({"p0": point, "p1": point}),
        }),
        note=_note("expected_points",
                   '{"p0": {"text": "...", "lines": [12]}, "p1": {"text": "...", "lines": [14]}}')
             + ' Return exactly the two points "p0" and "p1".',
    )


def answer_key_schema(point_ids: list[str]) -> ResponseSchema:
    review = _object({"reason": _STRING, "supported": {"type": "boolean"}})
    return ResponseSchema(
        name="answer_key_review",
        schema=_object({
            "answerable": {"type": "boolean"},
            "points": _object({point_id: review for point_id in point_ids}),
        }),
        note=_note("points", '{"p0": {"reason": "...", "supported": true}}'),
    )


def evaluation_schema(
    point_ids: list[str], *, function_source: str, start_line: int
) -> ResponseSchema:
    review = _object({
        "reason": _STRING,
        "status": _enum("covered", "partial", "missing", "incorrect"),
    })
    false_claim = _object({
        "claim": _STRING,
        "explanation": _STRING,
        "source_lines": _array(_line_number(function_source, start_line, substantive=False)),
    })
    return ResponseSchema(
        name="answer_evaluation",
        schema=_object({
            "point_reviews": _object({point_id: review for point_id in point_ids}),
            "false_claims": _array(false_claim),
            "strengths": _array(_STRING),
            "improvements": _array(_STRING),
            "overall_feedback": _STRING,
        }),
        note=_note("point_reviews", '{"p0": {"reason": "...", "status": "covered"}}')
             + " Every false claim needs at least one source line.",
    )


class _DuplicateKey(ValueError):
    pass


def _unique_keys(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise _DuplicateKey()
    return dict(pairs)


def keyed_to_list(raw: str, field: str, id_key: str) -> str:
    """Turns {"p0": {...}} under `field` into [{id_key: "p0", ...}].

    Anything unexpected is returned untouched, so that the strict validator
    rejects it. A list (plain JSON mode) is already in our format.
    """
    try:
        data = json.loads(raw, object_pairs_hook=_unique_keys)
        keyed = data[field]
    except (TypeError, KeyError, ValueError):
        return raw
    if not isinstance(keyed, dict) or not keyed:
        return raw
    if not all(
        _POINT_ID.match(key) and isinstance(value, dict) and id_key not in value
        for key, value in keyed.items()
    ):
        return raw
    data[field] = [{id_key: key, **value} for key, value in keyed.items()]
    return json.dumps(data)
