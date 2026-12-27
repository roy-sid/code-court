import json

import pytest

from app.services.answer_evaluation_service import AnswerEvaluationError, evaluate_answer


def response(feedback):
    return json.dumps({
        "point_reviews": [{"point_id": i, "status": "covered", "reason": "ok"} for i in ("p0", "p1")],
        "false_claims": [], "strengths": ["Clear"], "improvements": [], "overall_feedback": feedback,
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
        expected_points=[{"id": i, "text": "returns one", "lines": [2]} for i in ("p0", "p1")],
        candidate_answer="one", service=judge,
    )


@pytest.mark.parametrize("blank", ["", "  \n "])
def test_blank_feedback_recovers_on_retry(blank):
    judge = Judge(response(blank), response("Good."))
    assert run(judge)["overall_feedback"] == "Good."
    assert "overall_feedback must be a non-empty" in judge.prompts[1]
    assert response(blank) in judge.prompts[1]


@pytest.mark.parametrize("blank", ["", "  "])
def test_blank_feedback_twice_fails_closed(blank):
    judge = Judge(response(blank), response(blank))
    with pytest.raises(AnswerEvaluationError, match="overall_feedback"):
        run(judge)
    assert len(judge.prompts) == 2