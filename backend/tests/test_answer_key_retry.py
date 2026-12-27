import json

import pytest

from app.services.answer_key_service import AnswerKeyValidationError, validate_answer_key

POINTS = [{"id": i, "text": "claim", "lines": [1]} for i in ("p0", "p1")]


def review(*ids, supported=True):
    points = [{"id": i, "supported": supported, "reason": "r"} for i in ids]
    return json.dumps({"answerable": True, "points": points})


class Reviewer:
    def __init__(self, *responses):
        self.responses, self.prompts = list(responses), []

    def generate_structured_response(self, system_prompt, user_prompt):
        self.prompts.append(user_prompt)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def run(reviewer):
    return validate_answer_key("1|x = 1", "What happens here?", POINTS, service=reviewer)


def test_retry_succeeds_and_prompt_has_context():
    first = review("p0")
    reviewer = Reviewer(first, review("p0", "p1"))
    assert run(reviewer)["accepted"] is True
    assert "omitted these point IDs: p1." in reviewer.prompts[1]
    assert first in reviewer.prompts[1]


def test_still_missing_fails_after_one_retry():
    reviewer = Reviewer(review("p0"), review("p0"))
    with pytest.raises(AnswerKeyValidationError, match="p1"):
        run(reviewer)
    assert len(reviewer.prompts) == 2


def test_unsupported_on_retry_is_rejected():
    reviewer = Reviewer(review("p0"), review("p0", "p1", supported=False))
    assert run(reviewer)["accepted"] is False


def test_other_validation_errors_are_not_retried():
    reviewer = Reviewer("not json")
    with pytest.raises(AnswerKeyValidationError):
        run(reviewer)
    assert len(reviewer.prompts) == 1


def test_truncation_retry_still_applies_to_the_retry_call():
    reviewer = Reviewer(review("p0"), RuntimeError("truncated"), review("p0", "p1"))
    assert run(reviewer)["accepted"] is True
    assert reviewer.prompts[1] == reviewer.prompts[2]
