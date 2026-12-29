import json

import pytest

from app.services.answer_evaluation_service import AnswerEvaluationError, evaluate_answer

POINTS = [{"id": i, "text": "returns one", "lines": [2]} for i in ("p0", "p1")]
REVIEWS = [{"point_id": i, "status": "covered", "reason": "ok"} for i in ("p0", "p1")]
PARTIAL = json.dumps({"point_reviews": REVIEWS})
FULL = json.dumps({
    "point_reviews": REVIEWS,
    "false_claims": [],
    "strengths": ["Clear"],
    "improvements": [],
    "overall_feedback": "Good.",
})


class Judge:
    def __init__(self, *responses):
        self.responses, self.prompts = list(responses), []

    def generate_structured_response(self, system_prompt, user_prompt):
        self.prompts.append(user_prompt)
        return self.responses.pop(0)


def run(judge):
    return evaluate_answer(
        question="What is returned?", file_path="a.py", function_name="f",
        start_line=1, end_line=2, function_source="def f():\n    return 1",
        expected_points=POINTS, candidate_answer="one", service=judge,
    )


def test_missing_fields_recover_on_retry():
    judge = Judge(PARTIAL, FULL)
    assert run(judge)["score"] == 100
    assert "false_claims, strengths, improvements, overall_feedback" in judge.prompts[1]
    assert PARTIAL in judge.prompts[1]


def test_still_incomplete_fails_after_one_retry():
    judge = Judge(PARTIAL, PARTIAL)
    with pytest.raises(AnswerEvaluationError, match="schema validation"):
        run(judge)
    assert len(judge.prompts) == 2


@pytest.mark.parametrize("bad", ["not json", FULL.replace('"Good."', "5")])
def test_invalid_output_gets_one_repair_and_then_fails(bad):
    judge = Judge(bad, bad)
    with pytest.raises(AnswerEvaluationError):
        run(judge)
    assert len(judge.prompts) == 2