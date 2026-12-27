import json

import pytest

from app.services.answer_evaluation_service import AnswerEvaluationError, evaluate_answer

POINTS = [{"id": i, "text": "returns one", "lines": [2]} for i in ("p0", "p1")]
REVIEWS = [{"point_id": i, "status": "covered", "reason": "ok"} for i in ("p0", "p1")]
GOOD = {
    "point_reviews": REVIEWS,
    "false_claims": [],
    "strengths": ["Clear"],
    "improvements": [],
    "overall_feedback": "Good.",
}
BAD_KEY = {**GOOD, "point_reviews": [{"point_id_id": "p0", "status": "covered", "reason": "ok"}, REVIEWS[1]]}
MISSING_P1 = {**GOOD, "point_reviews": REVIEWS[:1]}
WRONG_TOP = {("reviews" if k == "point_reviews" else k): v for k, v in GOOD.items()}


class Judge:
    def __init__(self, *responses):
        self.responses, self.prompts = [json.dumps(r) for r in responses], []

    def generate_structured_response(self, system_prompt, user_prompt):
        self.prompts.append(user_prompt)
        return self.responses.pop(0)


def run(judge):
    return evaluate_answer(
        question="What is returned?", file_path="a.py", function_name="f",
        start_line=1, end_line=2, function_source="def f():\n    return 1",
        expected_points=POINTS, candidate_answer="one", service=judge,
    )


@pytest.mark.parametrize("bad,error", [
    (BAD_KEY, "point_id_id: Extra inputs"),
    (MISSING_P1, "p1 reviewed 0 times"),
    (WRONG_TOP, "reviews: Extra inputs"),
])
def test_observed_failures_are_repaired(bad, error):
    judge = Judge(bad, GOOD)
    assert run(judge)["score"] == 100
    prompt = judge.prompts[1]
    for part in (error, "REQUIRED JSON SCHEMA", "REQUIRED POINT IDS: p0, p1", json.dumps(bad)):
        assert part in prompt


@pytest.mark.parametrize("bad", [BAD_KEY, MISSING_P1, WRONG_TOP])
def test_second_bad_response_fails_closed(bad):
    judge = Judge(bad, bad, bad)
    with pytest.raises(AnswerEvaluationError):
        run(judge)
    # An existing missing-point retry may add one more call; never more than that.
    assert len(judge.prompts) <= 3


def test_wrong_value_type_is_not_retried():
    judge = Judge({**GOOD, "overall_feedback": 5})
    with pytest.raises(AnswerEvaluationError):
        run(judge)
    assert len(judge.prompts) == 1