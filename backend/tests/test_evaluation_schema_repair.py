import json
import logging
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
    for part in (error, "REQUIRED POINT IDS: p0, p1", json.dumps(bad)):
        assert part in prompt


@pytest.mark.parametrize("bad", [BAD_KEY, MISSING_P1, WRONG_TOP])
def test_second_bad_response_fails_closed(bad):
    judge = Judge(bad, bad, bad)
    with pytest.raises(AnswerEvaluationError):
        run(judge)
    # An existing missing-point retry may add one more call; never more than that.
    assert len(judge.prompts) <= 3


def test_wrong_value_type_is_repaired_only_once():
    judge = Judge({**GOOD, "overall_feedback": 5}, {**GOOD, "overall_feedback": 5})
    with pytest.raises(AnswerEvaluationError):
        run(judge)
    assert len(judge.prompts) == 2
def test_validation_failure_logs_safe_diagnostics(caplog):
    private_marker = "PRIVATE_MODEL_OUTPUT_SENTINEL"
    bad_response = {
        **GOOD,
        "point_reviews": [
            {
                "point_id_id": "p0",
                "status": "covered",
                "reason": private_marker,
            },
            REVIEWS[1],
        ],
    }
    judge = Judge(bad_response, bad_response)

    with caplog.at_level(logging.WARNING, logger="codecourt"):
        with pytest.raises(AnswerEvaluationError):
            run(judge)

    records = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "codecourt"
        and "evaluation_output_rejected" in record.getMessage()
    ]

    assert len(records) == 2

    for record in records:
        assert record["failure_category"] == "schema_validation"
        assert "extra_forbidden" in record["validation_error_types"]
        assert "missing" in record["validation_error_types"]
        assert record["structural_fault"] is True

    assert [record["attempt"] for record in records] == [1, 2]

    assert private_marker not in caplog.text
    assert "returns one" not in caplog.text