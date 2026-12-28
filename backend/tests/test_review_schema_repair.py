import json

import pytest

from app.services.answer_key_service import AnswerKeyValidationError, validate_answer_key

POINTS = [{"id": i, "text": "claim", "lines": [1]} for i in ("p0", "p1")]


def review(i, supported=True):
    return {"id": i, "supported": supported, "reason": "r"}


def response(*points):
    return json.dumps({"answerable": True, "points": list(points)})


MALFORMED = response(review("p0"), POINTS[1])  # p1 echoed back as an ExpectedPoint


class Reviewer:
    def __init__(self, *responses):
        self.responses, self.prompts = list(responses), []

    def generate_structured_response(self, system_prompt, user_prompt):
        self.system = system_prompt
        self.prompts.append(user_prompt)
        return self.responses.pop(0)


def run(reviewer):
    return validate_answer_key("1|x = 1", "What happens?", POINTS, service=reviewer)


def test_malformed_review_is_repaired():
    reviewer = Reviewer(MALFORMED, response(review("p0"), review("p1")))
    assert run(reviewer)["accepted"] is True
    for part in ("points.1.supported", "points.1.text", MALFORMED):
        assert part in reviewer.prompts[1]
    assert '"text" and "lines" are forbidden' in reviewer.system


def test_retry_exhaustion_fails_closed():
    reviewer = Reviewer(MALFORMED, MALFORMED)
    with pytest.raises(AnswerKeyValidationError, match="schema validation"):
        run(reviewer)
    assert len(reviewer.prompts) == 2


def test_repaired_but_unsupported_is_rejected():
    reviewer = Reviewer(MALFORMED, response(review("p0"), review("p1", False)))
    assert run(reviewer)["accepted"] is False


def test_wrong_type_gets_one_repair_and_is_never_coerced():
    bad = response(review("p0"), review("p1", "yes"))
    reviewer = Reviewer(bad, bad)
    with pytest.raises(AnswerKeyValidationError):
        run(reviewer)
    assert len(reviewer.prompts) == 2
