import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.schemas.question import Question
from app.services.answer_key_service import ANSWER_KEY_SYSTEM_PROMPT
from app.services.question_guardrails import (
    QuestionValidationError,
    validate_question,
)
from app.services.question_service import (
    InconclusiveQuestionError,
    NoValidQuestionError,
    SYSTEM_PROMPT,
    build_question_prompt,
    generate_question,
)
from app.services.sarvam_service import SarvamService

SAMPLE_START_LINE = 10
SAMPLE_SOURCE = "\n".join(
    [
        "def fetch_user(client, user_id):",         # 10
        "    # fetch record from upstream",          # 11
        "",                                          # 12
        "    try:",                                  # 13
        "        response = client.get(",            # 14
        "            f'/users/{user_id}',",          # 15
        "        )",                                 # 16
        "    except TimeoutError:",                  # 17
        "        return None",                       # 18
        "    else:",                                 # 19
        "        if response.status_code == 200:",   # 20
        "            return response.json()",        # 21
        "        elif response.status_code == 404:", # 22
        "            return {}",                     # 23
        "        elif:",                             # 24 (synthetic standalone elif:)
        "            raise ValueError('bad')",       # 25
    ]
)
SAMPLE_END_LINE = SAMPLE_START_LINE + len(SAMPLE_SOURCE.splitlines()) - 1

SAMPLE_FUNCTION = {
    "name": "fetch_user",
    "line": SAMPLE_START_LINE,
    "end_line": SAMPLE_END_LINE,
    "source": SAMPLE_SOURCE,
}


def make_valid_payload() -> dict:
    return {
        "question": "What happens when the upstream request raises a TimeoutError?",
        "category": "failure",
        "difficulty": "medium",
        "evidence_line": 17,
        "expected_points": [
            {
                "id": "p0",
                "text": "TimeoutError is caught and converted into a None return value.",
                "lines": [17, 18],
            },
            {
                "id": "p1",
                "text": "Callers cannot distinguish a timeout from other missing-user cases without extra context.",
                "lines": [18, 22],
            },
        ],
    }


def _validate(payload: dict) -> dict:
    return validate_question(
        json.dumps(payload),
        SAMPLE_SOURCE,
        start_line=SAMPLE_START_LINE,
        end_line=SAMPLE_END_LINE,
    )


def test_valid_structured_question():
    payload = make_valid_payload()

    result = _validate(payload)

    assert isinstance(result["question"], Question)
    assert result["question"].category == "failure"
    assert result["question"].difficulty == "medium"
    assert result["question"].evidence_line == 17
    assert len(result["question"].expected_points) == 2
    assert result["question"].expected_points[0].id == "p0"
    assert result["question"].expected_points[0].lines == [17, 18]
    assert result["evidence"] == {
        "line": 17,
        "quote": "except TimeoutError:",
    }


def test_invalid_json_raises_validation_error():
    with pytest.raises(QuestionValidationError, match="not valid JSON"):
        validate_question(
            "{not valid json",
            SAMPLE_SOURCE,
            start_line=SAMPLE_START_LINE,
            end_line=SAMPLE_END_LINE,
        )


def test_duplicate_point_ids_rejected():
    payload = make_valid_payload()
    payload["expected_points"][1]["id"] = "p0"

    with pytest.raises(ValidationError, match="Duplicate expected point id"):
        Question.model_validate(payload)

    with pytest.raises(QuestionValidationError, match="Duplicate expected point id"):
        _validate(payload)


def _accepted_review(payload: dict) -> str:
    return json.dumps(
        {
            "answerable": True,
            "points": [
                {
                    "id": point["id"],
                    "supported": True,
                    "reason": "The visible code supports this point.",
                }
                for point in payload["expected_points"]
            ],
        }
    )


def test_duplicate_point_ids_with_whitespace_rejected():
    payload = make_valid_payload()
    payload["expected_points"][1]["id"] = " p0 "

    with pytest.raises(QuestionValidationError, match="Duplicate expected point id"):
        _validate(payload)


@pytest.mark.parametrize("bad_text", [None, "", "   "])
def test_missing_or_empty_point_text_rejected(bad_text):
    payload = make_valid_payload()
    if bad_text is None:
        del payload["expected_points"][0]["text"]
    else:
        payload["expected_points"][0]["text"] = bad_text

    with pytest.raises(QuestionValidationError, match="schema validation"):
        _validate(payload)


@pytest.mark.parametrize("bad_lines", [None, [], [0], [-5]])
def test_empty_or_invalid_supporting_lines_rejected(bad_lines):
    payload = make_valid_payload()
    if bad_lines is None:
        del payload["expected_points"][0]["lines"]
    else:
        payload["expected_points"][0]["lines"] = bad_lines

    with pytest.raises(QuestionValidationError, match="schema validation"):
        _validate(payload)


@pytest.mark.parametrize("outside_line", [9, 26, 999])
def test_supporting_line_outside_function_rejected(outside_line):
    payload = make_valid_payload()
    payload["expected_points"][0]["lines"] = [outside_line]

    with pytest.raises(QuestionValidationError, match="outside the selected function"):
        _validate(payload)


def test_supporting_line_past_source_length_rejected():
    payload = make_valid_payload()
    payload["expected_points"][0]["lines"] = [SAMPLE_END_LINE + 1]

    with pytest.raises(QuestionValidationError, match="could not be found in the source"):
        validate_question(
            json.dumps(payload),
            SAMPLE_SOURCE,
            start_line=SAMPLE_START_LINE,
            end_line=SAMPLE_END_LINE + 5,
        )


@pytest.mark.parametrize(
    ("line_number", "expected_reason"),
    [
        (12, "blank"),
        (11, "comment-only"),
        (13, "structurally meaningless"),
        (19, "structurally meaningless"),
        (24, "structurally meaningless"),
        (16, "bracket-only"),
    ],
)
def test_meaningless_supporting_lines_rejected(line_number, expected_reason):
    payload = make_valid_payload()
    payload["expected_points"][1]["lines"] = [line_number]

    with pytest.raises(QuestionValidationError, match=expected_reason):
        _validate(payload)


@pytest.mark.parametrize("outside_line", [1, 9, 26])
def test_evidence_line_outside_function_rejected(outside_line):
    payload = make_valid_payload()
    payload["evidence_line"] = outside_line

    with pytest.raises(QuestionValidationError, match="outside the selected function"):
        _validate(payload)


@pytest.mark.parametrize(
    ("line_number", "expected_reason"),
    [
        (12, "blank"),
        (11, "comment-only"),
        (13, "structurally meaningless"),
        (16, "bracket-only"),
    ],
)
def test_meaningless_evidence_line_rejected(line_number, expected_reason):
    payload = make_valid_payload()
    payload["evidence_line"] = line_number

    with pytest.raises(QuestionValidationError, match=expected_reason):
        _validate(payload)


def test_extra_fields_and_existing_constraints_preserved():
    payload = make_valid_payload()
    payload["unexpected"] = True
    with pytest.raises(ValidationError):
        Question.model_validate(payload)

    payload = make_valid_payload()
    payload["category"] = "style"
    with pytest.raises(ValidationError):
        Question.model_validate(payload)

    payload = make_valid_payload()
    payload["difficulty"] = "impossible"
    with pytest.raises(ValidationError):
        Question.model_validate(payload)

    payload = make_valid_payload()
    payload["question"] = "Short?"
    with pytest.raises(ValidationError):
        Question.model_validate(payload)

    payload = make_valid_payload()
    payload["expected_points"] = [payload["expected_points"][0]]
    with pytest.raises(ValidationError):
        Question.model_validate(payload)


@pytest.mark.parametrize("bad_id", ["p", "P0", "a0", "point_0", "p-1", "p0a", "0"])
def test_invalid_point_id_pattern_rejected(bad_id):
    payload = make_valid_payload()
    payload["expected_points"][0]["id"] = bad_id

    with pytest.raises(ValidationError):
        Question.model_validate(payload)

    with pytest.raises(QuestionValidationError, match="schema validation"):
        _validate(payload)


def test_duplicate_supporting_lines_within_point_rejected():
    payload = make_valid_payload()
    payload["expected_points"][0]["lines"] = [17, 17]

    with pytest.raises(
        ValidationError,
        match="Duplicate supporting line numbers",
    ):
        Question.model_validate(payload)

    with pytest.raises(
        QuestionValidationError,
        match="Duplicate supporting line numbers",
    ):
        _validate(payload)


def test_generate_question_hides_expected_points_from_public_question(monkeypatch):
    valid_payload = make_valid_payload()
    captured = {}

    def mock_init(self):
        pass

    def mock_generate(self, system_prompt, user_prompt):
        if system_prompt == ANSWER_KEY_SYSTEM_PROMPT:
            return _accepted_review(valid_payload)
        captured["system_prompt"] = system_prompt
        captured["user_prompt"] = user_prompt
        return json.dumps(valid_payload)

    monkeypatch.setattr(SarvamService, "__init__", mock_init)
    monkeypatch.setattr(
        SarvamService,
        "generate_structured_response",
        mock_generate,
    )

    result = generate_question("app/client.py", SAMPLE_FUNCTION)

    assert result["file_path"] == "app/client.py"
    assert result["line_range"] == {
        "start": SAMPLE_START_LINE,
        "end": SAMPLE_END_LINE,
    }
    assert "expected_points" not in result["question"]
    assert result["question"] == {
        "question": valid_payload["question"],
        "category": valid_payload["category"],
        "difficulty": valid_payload["difficulty"],
        "evidence_line": valid_payload["evidence_line"],
    }
    assert result["evidence"] == {
        "line": 17,
        "quote": "except TimeoutError:",
    }
    assert result["expected_points"] == valid_payload["expected_points"]
    assert result["answer_key_validation"]["accepted"] is True

    assert captured["system_prompt"] == SYSTEM_PROMPT
    assert "FILE: app/client.py" in captured["user_prompt"]
    assert "FUNCTION: fetch_user" in captured["user_prompt"]
    assert "10|def fetch_user(client, user_id):" in captured["user_prompt"]


def test_generate_question_retries_once_on_validation_failure(monkeypatch):
    invalid_payload = deepcopy(make_valid_payload())
    invalid_payload["expected_points"][0]["lines"] = [12]  # blank line
    valid_payload = make_valid_payload()
    calls = []

    def mock_init(self):
        pass

    def mock_generate(self, system_prompt, user_prompt):
        if system_prompt == ANSWER_KEY_SYSTEM_PROMPT:
            return _accepted_review(valid_payload)
        calls.append(user_prompt)
        if len(calls) == 1:
            return json.dumps(invalid_payload)
        return json.dumps(valid_payload)

    monkeypatch.setattr(SarvamService, "__init__", mock_init)
    monkeypatch.setattr(
        SarvamService,
        "generate_structured_response",
        mock_generate,
    )

    result = generate_question("app/client.py", SAMPLE_FUNCTION)

    assert len(calls) == 2
    assert "previous generation failed validation" in calls[1]
    assert "expected_points" not in result["question"]
    assert result["expected_points"] == valid_payload["expected_points"]


def test_generate_question_is_inconclusive_after_two_invalid_attempts(monkeypatch):
    invalid_payload = deepcopy(make_valid_payload())
    invalid_payload["expected_points"][0]["lines"] = [999]
    calls = 0

    def mock_init(self):
        pass

    def mock_generate(self, system_prompt, user_prompt):
        nonlocal calls
        calls += 1
        return json.dumps(invalid_payload)

    monkeypatch.setattr(SarvamService, "__init__", mock_init)
    monkeypatch.setattr(
        SarvamService,
        "generate_structured_response",
        mock_generate,
    )

    # A badly formed reply is not a verdict on the function, so it is not rejected.
    with pytest.raises(InconclusiveQuestionError) as exc_info:
        generate_question("app/client.py", SAMPLE_FUNCTION)

    assert exc_info.value.rejected == []
    assert len(exc_info.value.inconclusive) == 1
    assert calls == 2


def test_build_question_prompt_preserves_metadata_and_line_numbers():
    prompt = build_question_prompt("app/client.py", SAMPLE_FUNCTION)

    assert "FILE: app/client.py" in prompt
    assert "FUNCTION: fetch_user" in prompt
    assert f"START_LINE: {SAMPLE_START_LINE}" in prompt
    assert f"END_LINE: {SAMPLE_END_LINE}" in prompt
    assert "17|    except TimeoutError:" in prompt
