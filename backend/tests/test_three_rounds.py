import json

import pytest

from app.services.answer_evaluation_service import evaluate_answer
from app.services.trial_service import TrialError, TrialManager

GOOD = json.dumps({
    "point_reviews": [{"point_id": i, "status": "covered", "reason": "ok", "answer": "x"} for i in ("p0", "p1")],
    "false_claims": [], "strengths": ["Clear"], "improvements": [], "overall_feedback": "Good.",
})


class Judge:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), 0

    def generate_structured_response(self, system_prompt, user_prompt):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def generator(path, function, fallback_candidates=None):
    return {
        "file_path": path,
        "line_range": {"start": function["line"], "end": function["end_line"]},
        "question": {"question": "What is returned?", "category": "edge_case", "difficulty": "easy"},
        "expected_points": [{"id": i, "text": "returns one", "lines": [2]} for i in ("p0", "p1")],
    }


def test_three_rounds_with_recovery_and_no_fourth():
    manager = TrialManager()
    candidates = [
        {"file_path": f"{n}.py", "name": "f", "line": 1, "end_line": 2, "source": "def f():\n    return 1"}
        for n in range(4)
    ]
    trial = manager.create_trial("o/r", candidates)
    judges = [
        Judge(GOOD),
        Judge("{}", "{}", GOOD),  # fails twice, then the same answer is resubmitted
        Judge(RuntimeError("response was truncated"), GOOD),
    ]
    for number, judge in enumerate(judges, 1):
        question = manager.generate_next_question(trial.trial_id, generator=generator)

        def submit():
            return manager.submit_answer(
                trial.trial_id, question["question_id"], "one",
                evaluator=lambda **kw: evaluate_answer(**kw, service=judge),
            )

        if number == 2:
            with pytest.raises(TrialError) as failure:
                submit()
            assert failure.value.retryable and judge.calls == 2
        result = submit()
        assert (result["round_number"], result["trial_finished"]) == (number, number == 3)
        calls = judge.calls
        assert submit() == result and judge.calls == calls  # replayed, not re-judged

    with pytest.raises(TrialError):
        manager.generate_next_question(trial.trial_id, generator=generator)


def test_truncated_twice_stops_after_two_calls():
    judge = Judge(RuntimeError("truncated"), RuntimeError("truncated"))
    with pytest.raises(Exception, match="truncated"):
        evaluate_answer(
            question="What is returned?", file_path="a.py", function_name="f", start_line=1,
            end_line=2, function_source="def f():\n    return 1",
            expected_points=generator("a.py", {"line": 1, "end_line": 2})["expected_points"],
            candidate_answer="one", service=judge,
        )
    assert judge.calls == 2