import json

import pytest

from app.services.answer_key_service import (
    ANSWER_KEY_SYSTEM_PROMPT,
    AnswerKeyValidationError,
    validate_answer_key,
    validate_answer_key_response,
)
from app.services.question_service import (
    NoValidQuestionError,
    generate_question,
)
from app.services.sarvam_service import SarvamService

CANDIDATE_1 = {
    "name": "parse_ratio",
    "file_path": "app/math_utils.py",
    "line": 10,
    "end_line": 15,
    "source": "\n".join(
        [
            "def parse_ratio(num, den):",       # 10
            "    if den == 0:",                  # 11
            "        raise ValueError('zero')",  # 12
            "    ratio = num / den",             # 13
            "    return round(ratio, 2)",        # 14
            "    # unreachable",                 # 15
        ]
    ),
}

CANDIDATE_2 = {
    "name": "get_timeout",
    "file_path": "app/config.py",
    "line": 30,
    "end_line": 34,
    "source": "\n".join(
        [
            "def get_timeout(settings):",                # 30
            "    raw = settings.get('timeout', 5)",      # 31
            "    if raw <= 0:",                          # 32
            "        return 5",                          # 33
            "    return raw",                            # 34
        ]
    ),
}

CANDIDATE_3 = {
    "name": "should_never_be_used",
    "file_path": "app/unused.py",
    "line": 50,
    "end_line": 53,
    "source": "\n".join(
        [
            "def should_never_be_used(x):",  # 50
            "    if x is None:",             # 51
            "        return 0",              # 52
            "    return x + 1",              # 53
        ]
    ),
}


def make_question_payload_1() -> dict:
    return {
        "question": "What happens when den is zero in parse_ratio?",
        "category": "edge_case",
        "difficulty": "easy",
        "evidence_line": 11,
        "expected_points": [
            {
                "id": "p0",
                "text": "The zero check triggers a ValueError before division occurs.",
                "lines": [11, 12],
            },
            {
                "id": "p1",
                "text": "Non-zero denominators proceed to division and rounding to 2 decimals.",
                "lines": [13, 14],
            },
        ],
    }


def make_question_payload_2() -> dict:
    return {
        "question": "What value is returned when timeout is configured as a negative number?",
        "category": "edge_case",
        "difficulty": "easy",
        "evidence_line": 32,
        "expected_points": [
            {
                "id": "p0",
                "text": "Values less than or equal to zero fall back to the default timeout of 5.",
                "lines": [32, 33],
            },
            {
                "id": "p1",
                "text": "Positive values bypass the fallback and are returned directly.",
                "lines": [34],
            },
        ],
    }


def make_review_payload(
    *,
    answerable: bool = True,
    p0_supported: bool = True,
    p1_supported: bool = True,
) -> dict:
    return {
        "answerable": answerable,
        "points": [
            {
                "id": "p0",
                "supported": p0_supported,
                "reason": "Checked against the visible lines.",
            },
            {
                "id": "p1",
                "supported": p1_supported,
                "reason": "Checked against the return statement.",
            },
        ],
    }


class FakeSarvamService:
    def __init__(self, handler):
        self._handler = handler
        self.calls = []

    def generate_structured_response(self, system_prompt, user_prompt):
        self.calls.append((system_prompt, user_prompt))
        return self._handler(system_prompt, user_prompt)


def test_all_points_supported_accepted():
    raw = json.dumps(make_review_payload())

    result = validate_answer_key_response(raw, ["p0", "p1"])

    assert result["accepted"] is True
    assert result["answerable"] is True
    assert len(result["points"]) == 2
    assert [p["id"] for p in result["points"]] == ["p0", "p1"]


def test_one_point_unsupported_rejected():
    raw = json.dumps(make_review_payload(answerable=True, p1_supported=False))

    result = validate_answer_key_response(raw, ["p0", "p1"])

    assert result["accepted"] is False
    assert result["answerable"] is True
    assert len(result["points"]) == 2


def test_answerable_false_rejected_even_if_points_supported():
    raw = json.dumps(make_review_payload(answerable=False))

    result = validate_answer_key_response(raw, ["p0", "p1"])

    assert result["accepted"] is False
    assert result["answerable"] is False
    assert len(result["points"]) == 2


@pytest.mark.parametrize("bad_answerable", ["true", "false", 1, 0, None])
def test_non_boolean_answerable_rejected(bad_answerable):
    payload = make_review_payload()
    payload["answerable"] = bad_answerable

    with pytest.raises(AnswerKeyValidationError, match="schema validation"):
        validate_answer_key_response(json.dumps(payload), ["p0", "p1"])


def test_missing_point_id_rejected():
    payload = make_review_payload()
    payload["points"] = [payload["points"][0]]

    with pytest.raises(AnswerKeyValidationError, match="Missing point ID"):
        validate_answer_key_response(json.dumps(payload), ["p0", "p1"])


def test_duplicate_point_id_rejected():
    payload = make_review_payload()
    payload["points"][1]["id"] = "p0"

    with pytest.raises(AnswerKeyValidationError, match="Duplicate point ID"):
        validate_answer_key_response(json.dumps(payload), ["p0", "p1"])


def test_unknown_point_id_rejected():
    payload = make_review_payload()
    payload["points"][1]["id"] = "p99"

    with pytest.raises(AnswerKeyValidationError, match="Unknown point ID"):
        validate_answer_key_response(json.dumps(payload), ["p0", "p1"])


def test_invalid_json_rejected():
    with pytest.raises(AnswerKeyValidationError, match="not valid JSON"):
        validate_answer_key_response("{not-json", ["p0", "p1"])


@pytest.mark.parametrize("bad_reason", [None, "", "   "])
def test_missing_or_empty_reason_rejected(bad_reason):
    payload = make_review_payload()
    if bad_reason is None:
        del payload["points"][0]["reason"]
    else:
        payload["points"][0]["reason"] = bad_reason

    with pytest.raises(AnswerKeyValidationError, match="schema validation"):
        validate_answer_key_response(json.dumps(payload), ["p0", "p1"])


def test_validate_answer_key_sends_source_question_and_points():
    payload = make_question_payload_1()
    service = FakeSarvamService(
        lambda sys_prompt, user_prompt: json.dumps(make_review_payload())
    )
    numbered = "10|def parse_ratio(num, den):\n11|    if den == 0:"

    result = validate_answer_key(
        numbered_source=numbered,
        question=payload["question"],
        expected_points=payload["expected_points"],
        service=service,
    )

    assert result["accepted"] is True
    assert len(service.calls) == 1
    sys_prompt, user_prompt = service.calls[0]
    assert sys_prompt == ANSWER_KEY_SYSTEM_PROMPT
    assert numbered in user_prompt
    assert payload["question"] in user_prompt
    assert '"id": "p0"' in user_prompt
    assert '"lines": [' in user_prompt


def test_validate_answer_key_model_failure_raises_error():
    payload = make_question_payload_1()

    def failing_handler(sys_prompt, user_prompt):
        raise RuntimeError("API timeout")

    service = FakeSarvamService(failing_handler)

    with pytest.raises(AnswerKeyValidationError, match="model call failed"):
        validate_answer_key(
            numbered_source="10|def parse_ratio(num, den):",
            question=payload["question"],
            expected_points=payload["expected_points"],
            service=service,
        )


def test_first_candidate_rejected_second_accepted(monkeypatch):
    seen_prompts = []

    def mock_init(self):
        pass

    def mock_generate(self, system_prompt, user_prompt):
        seen_prompts.append((system_prompt, user_prompt))
        if system_prompt == ANSWER_KEY_SYSTEM_PROMPT:
            if "parse_ratio" in user_prompt:
                return json.dumps(
                    make_review_payload(answerable=True, p1_supported=False)
                )
            return json.dumps(make_review_payload(answerable=True))

        if "FUNCTION: parse_ratio" in user_prompt:
            return json.dumps(make_question_payload_1())
        return json.dumps(make_question_payload_2())

    monkeypatch.setattr(SarvamService, "__init__", mock_init)
    monkeypatch.setattr(
        SarvamService,
        "generate_structured_response",
        mock_generate,
    )

    result = generate_question(
        CANDIDATE_1["file_path"],
        CANDIDATE_1,
        fallback_candidates=[CANDIDATE_2, CANDIDATE_3],
    )

    assert result["file_path"] == "app/config.py"
    assert result["line_range"] == {"start": 30, "end": 34}
    assert "expected_points" not in result["question"]
    assert result["expected_points"] == make_question_payload_2()["expected_points"]
    assert result["answer_key_validation"]["accepted"] is True
    assert all("should_never_be_used" not in prompt for _, prompt in seen_prompts)


def test_both_candidates_rejected_raises_503_error(monkeypatch):
    gen_candidates = []

    def mock_init(self):
        pass

    def mock_generate(self, system_prompt, user_prompt):
        if system_prompt == ANSWER_KEY_SYSTEM_PROMPT:
            return json.dumps(make_review_payload(answerable=False))

        if "FUNCTION: parse_ratio" in user_prompt:
            gen_candidates.append("parse_ratio")
            return json.dumps(make_question_payload_1())
        if "FUNCTION: get_timeout" in user_prompt:
            gen_candidates.append("get_timeout")
            return json.dumps(make_question_payload_2())
        gen_candidates.append("should_never_be_used")
        return json.dumps(make_question_payload_2())

    monkeypatch.setattr(SarvamService, "__init__", mock_init)
    monkeypatch.setattr(
        SarvamService,
        "generate_structured_response",
        mock_generate,
    )

    with pytest.raises(NoValidQuestionError, match="NO_VALID_QUESTION") as exc_info:
        generate_question(
            CANDIDATE_1["file_path"],
            CANDIDATE_1,
            fallback_candidates=[CANDIDATE_2, CANDIDATE_3],
        )

    assert exc_info.value.code == "NO_VALID_QUESTION"
    assert exc_info.value.status_code == 503
    assert gen_candidates == ["parse_ratio", "get_timeout"]


def test_generation_model_failure_retries_then_succeeds(monkeypatch):
    gen_attempts = 0
    review_calls = 0

    def mock_init(self):
        pass

    def mock_generate(self, system_prompt, user_prompt):
        nonlocal gen_attempts, review_calls
        if system_prompt == ANSWER_KEY_SYSTEM_PROMPT:
            review_calls += 1
            return json.dumps(make_review_payload())

        gen_attempts += 1
        if gen_attempts == 1:
            raise RuntimeError("Transient Sarvam failure")
        return json.dumps(make_question_payload_1())

    monkeypatch.setattr(SarvamService, "__init__", mock_init)
    monkeypatch.setattr(
        SarvamService,
        "generate_structured_response",
        mock_generate,
    )

    result = generate_question(CANDIDATE_1["file_path"], CANDIDATE_1)

    assert gen_attempts == 2
    assert review_calls == 1
    assert result["file_path"] == "app/math_utils.py"
    assert "expected_points" not in result["question"]


def test_generation_fails_twice_then_falls_back_to_second_candidate(monkeypatch):
    c1_attempts = 0
    c2_attempts = 0

    def mock_init(self):
        pass

    def mock_generate(self, system_prompt, user_prompt):
        nonlocal c1_attempts, c2_attempts
        if system_prompt == ANSWER_KEY_SYSTEM_PROMPT:
            return json.dumps(make_review_payload())

        if "FUNCTION: parse_ratio" in user_prompt:
            c1_attempts += 1
            raise RuntimeError("Model failure on candidate 1")

        c2_attempts += 1
        return json.dumps(make_question_payload_2())

    monkeypatch.setattr(SarvamService, "__init__", mock_init)
    monkeypatch.setattr(
        SarvamService,
        "generate_structured_response",
        mock_generate,
    )

    result = generate_question(
        CANDIDATE_1["file_path"],
        CANDIDATE_1,
        fallback_candidates=[CANDIDATE_2],
    )

    assert c1_attempts == 2
    assert c2_attempts == 1
    assert result["file_path"] == "app/config.py"
    assert "expected_points" not in result["question"]


def test_answer_key_model_failure_fails_closed_and_tries_next_candidate(monkeypatch):
    def mock_init(self):
        pass

    def mock_generate(self, system_prompt, user_prompt):
        if system_prompt == ANSWER_KEY_SYSTEM_PROMPT:
            if "parse_ratio" in user_prompt:
                raise RuntimeError("Reviewer call failed")
            return json.dumps(make_review_payload())

        if "FUNCTION: parse_ratio" in user_prompt:
            return json.dumps(make_question_payload_1())
        return json.dumps(make_question_payload_2())

    monkeypatch.setattr(SarvamService, "__init__", mock_init)
    monkeypatch.setattr(
        SarvamService,
        "generate_structured_response",
        mock_generate,
    )

    result = generate_question(
        CANDIDATE_1["file_path"],
        CANDIDATE_1,
        fallback_candidates=[CANDIDATE_2],
    )

    assert result["file_path"] == "app/config.py"
    assert "expected_points" not in result["question"]
def test_truncated_answer_key_response_retries_and_succeeds():
    payload = make_question_payload_1()
    attempts = 0

    def handler(sys_prompt, user_prompt):
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            raise RuntimeError(
                "Sarvam response was truncated because the token limit was reached."
            )

        return json.dumps(make_review_payload())

    service = FakeSarvamService(handler)

    result = validate_answer_key(
        numbered_source="10|def parse_ratio(num, den):",
        question=payload["question"],
        expected_points=payload["expected_points"],
        service=service,
    )

    assert result["accepted"] is True
    assert attempts == 2
    assert len(service.calls) == 2


def test_persistent_truncation_fails_closed():
    payload = make_question_payload_1()

    def handler(sys_prompt, user_prompt):
        raise RuntimeError("Sarvam response was truncated.")

    service = FakeSarvamService(handler)

    with pytest.raises(
        AnswerKeyValidationError,
        match="model call failed",
    ):
        validate_answer_key(
            numbered_source="10|def parse_ratio(num, den):",
            question=payload["question"],
            expected_points=payload["expected_points"],
            service=service,
        )

    assert len(service.calls) == 2