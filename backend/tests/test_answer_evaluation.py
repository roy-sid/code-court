import json

import pytest

from app.services.answer_evaluation_service import (
    EVALUATION_SYSTEM_PROMPT,
    AnswerEvaluationError,
    EvaluatedPointReview,
    EvaluationServiceUnavailableError,
    compute_score_and_verdict,
    evaluate_answer,
    to_public_evaluation,
    validate_evaluation_response,
)

SAMPLE_START_LINE = 20
SAMPLE_SOURCE = "\n".join(
    [
        "def fetch_item(cache, key, loader):",  # 20
        "    if key in cache:",                  # 21
        "        return cache[key]",             # 22
        "    value = loader(key)",               # 23
        "    cache[key] = value",                # 24
        "    return value",                      # 25
    ]
)
SAMPLE_END_LINE = SAMPLE_START_LINE + len(SAMPLE_SOURCE.splitlines()) - 1

EXPECTED_POINTS = [
    {
        "id": "p0",
        "text": "If the key is already cached, the stored value is returned without calling loader.",
        "lines": [21, 22],
    },
    {
        "id": "p1",
        "text": "On a cache miss, loader is called and its result is stored in cache before returning.",
        "lines": [23, 24, 25],
    },
]


def make_model_output(
    *,
    p0_status: str = "covered",
    p1_status: str = "covered",
    false_claims: list[dict] | None = None,
) -> dict:
    return {
        "point_reviews": [
            {
                "point_id": "p0",
                "status": p0_status,
                "reason": "Evaluated against lines 21-22.",
            },
            {
                "point_id": "p1",
                "status": p1_status,
                "reason": "Evaluated against lines 23-25.",
            },
        ],
        "false_claims": [] if false_claims is None else false_claims,
        "strengths": ["Clear explanation of cache lookup."],
        "improvements": ["Mention when loader is invoked."],
        "overall_feedback": "Solid technical explanation.",
    }


class FakeSarvamService:
    def __init__(self, handler):
        self._handler = handler
        self.calls = []

    def generate_structured_response(self, system_prompt, user_prompt):
        self.calls.append((system_prompt, user_prompt))
        return self._handler(system_prompt, user_prompt)


def _validate(payload: dict, expected_ids=("p0", "p1")) -> dict:
    return validate_evaluation_response(
        json.dumps(payload),
        expected_point_ids=expected_ids,
        function_source=SAMPLE_SOURCE,
        start_line=SAMPLE_START_LINE,
        end_line=SAMPLE_END_LINE,
    )


def test_fully_correct_answer():
    result = _validate(make_model_output(p0_status="covered", p1_status="covered"))

    assert result["score"] == 100
    assert result["verdict"] == "correct"
    assert result["false_claims"] == []
    assert len(result["point_reviews"]) == 2


def test_partially_correct_answer():
    result = _validate(make_model_output(p0_status="covered", p1_status="partial"))
    assert result["score"] == 75
    assert result["verdict"] == "partially_correct"

    boundary = _validate(make_model_output(p0_status="covered", p1_status="missing"))
    assert boundary["score"] == 50
    assert boundary["verdict"] == "partially_correct"


def test_completely_missing_answer_points():
    result = _validate(make_model_output(p0_status="missing", p1_status="missing"))

    assert result["score"] == 0
    assert result["verdict"] == "incorrect"


def test_technically_incorrect_answer():
    result = _validate(make_model_output(p0_status="incorrect", p1_status="incorrect"))
    assert result["score"] == 0
    assert result["verdict"] == "incorrect"

    partial_incorrect = _validate(
        make_model_output(p0_status="partial", p1_status="incorrect")
    )
    assert partial_incorrect["score"] == 25
    assert partial_incorrect["verdict"] == "incorrect"


def test_three_point_threshold_rounding():
    reviews = [
        EvaluatedPointReview(point_id="p0", status="covered", reason="ok"),
        EvaluatedPointReview(point_id="p1", status="covered", reason="ok"),
        EvaluatedPointReview(point_id="p2", status="partial", reason="partial"),
    ]
    score, verdict = compute_score_and_verdict(reviews)
    assert score == 83
    assert verdict == "correct"


def test_valid_alternative_wording_prompt_and_credit():
    service = FakeSarvamService(
        lambda sys_prompt, user_prompt: json.dumps(
            make_model_output(p0_status="covered", p1_status="covered")
        )
    )

    result = evaluate_answer(
        question="How does fetch_item handle a key that is already present vs absent?",
        category="edge_case",
        difficulty="easy",
        file_path="src/cache.py",
        function_name="fetch_item",
        start_line=SAMPLE_START_LINE,
        end_line=SAMPLE_END_LINE,
        function_source=SAMPLE_SOURCE,
        expected_points=EXPECTED_POINTS,
        candidate_answer="Hits bypass loader and return the saved entry; misses compute, memoize, and return.",
        service=service,
    )

    assert result["score"] == 100
    assert result["verdict"] == "correct"
    assert len(service.calls) == 1
    sys_prompt, user_prompt = service.calls[0]
    assert sys_prompt == EVALUATION_SYSTEM_PROMPT
    assert "equivalent explanations" in sys_prompt.lower()
    assert "FILE: src/cache.py" in user_prompt
    assert "FUNCTION: fetch_item" in user_prompt
    assert "CATEGORY: edge_case" in user_prompt
    assert "DIFFICULTY: easy" in user_prompt
    assert "21|    if key in cache:" in user_prompt
    assert '"id": "p0"' in user_prompt
    assert "Hits bypass loader" in user_prompt


def test_false_technical_claim_recorded_without_extra_penalty():
    payload = make_model_output(
        p0_status="covered",
        p1_status="covered",
        false_claims=[
            {
                "claim": "The function deletes the entry after returning it.",
                "explanation": "Lines 24-25 store the value in cache and return it without deletion.",
                "source_lines": [24, 25],
            }
        ],
    )

    result = _validate(payload)

    assert result["score"] == 100
    assert result["verdict"] == "correct"
    assert len(result["false_claims"]) == 1
    assert result["false_claims"][0]["source_lines"] == [24, 25]

    public = to_public_evaluation(result)
    assert "point_reviews" not in public
    assert "p0" not in json.dumps(public)
    assert public["false_claims"] == result["false_claims"]


def test_empty_false_claims_list_accepted():
    result = _validate(make_model_output(false_claims=[]))
    assert result["false_claims"] == []


def test_malformed_json_rejected():
    with pytest.raises(AnswerEvaluationError, match="not valid JSON"):
        validate_evaluation_response(
            "{broken-json",
            expected_point_ids=["p0", "p1"],
            function_source=SAMPLE_SOURCE,
            start_line=SAMPLE_START_LINE,
            end_line=SAMPLE_END_LINE,
        )


def test_missing_expected_point_review_rejected():
    payload = make_model_output()
    payload["point_reviews"] = [payload["point_reviews"][0]]

    with pytest.raises(AnswerEvaluationError, match="Missing point review"):
        _validate(payload)


def test_duplicate_point_ids_rejected():
    payload = make_model_output()
    payload["point_reviews"][1]["point_id"] = "p0"

    with pytest.raises(AnswerEvaluationError, match="Duplicate point ID"):
        _validate(payload)


def test_unknown_point_ids_rejected():
    payload = make_model_output()
    payload["point_reviews"][1]["point_id"] = "p99"

    with pytest.raises(AnswerEvaluationError, match="Unknown point ID"):
        _validate(payload)


def test_invalid_status_rejected():
    payload = make_model_output()
    payload["point_reviews"][0]["status"] = "excellent"

    with pytest.raises(AnswerEvaluationError, match="schema validation"):
        _validate(payload)


def test_empty_reasoning_rejected():
    payload = make_model_output()
    payload["point_reviews"][0]["reason"] = "   "

    with pytest.raises(AnswerEvaluationError, match="schema validation"):
        _validate(payload)


def test_extra_unknown_field_rejected():
    payload = make_model_output()
    payload["score"] = 99

    with pytest.raises(AnswerEvaluationError, match="schema validation"):
        _validate(payload)


@pytest.mark.parametrize("bad_line", [19, 26, 100])
def test_invalid_source_line_reference_rejected(bad_line):
    payload = make_model_output(
        false_claims=[
            {
                "claim": "Calls database.",
                "explanation": "No database call exists.",
                "source_lines": [bad_line],
            }
        ]
    )

    with pytest.raises(AnswerEvaluationError, match="outside the function range"):
        _validate(payload)


def test_source_line_past_source_length_rejected():
    payload = make_model_output(
        false_claims=[
            {
                "claim": "Writes to disk.",
                "explanation": "Line does not exist.",
                "source_lines": [SAMPLE_END_LINE + 1],
            }
        ]
    )

    with pytest.raises(AnswerEvaluationError, match="does not exist in the function source"):
        validate_evaluation_response(
            json.dumps(payload),
            expected_point_ids=["p0", "p1"],
            function_source=SAMPLE_SOURCE,
            start_line=SAMPLE_START_LINE,
            end_line=SAMPLE_END_LINE + 5,
        )


def test_empty_expected_point_list_rejected():
    with pytest.raises(AnswerEvaluationError, match="empty expected-point list"):
        compute_score_and_verdict([])

    with pytest.raises(AnswerEvaluationError, match="empty expected-point list"):
        validate_evaluation_response(
            json.dumps(make_model_output()),
            expected_point_ids=[],
            function_source=SAMPLE_SOURCE,
            start_line=SAMPLE_START_LINE,
            end_line=SAMPLE_END_LINE,
        )

    service = FakeSarvamService(lambda s, u: json.dumps(make_model_output()))
    with pytest.raises(AnswerEvaluationError, match="empty expected-point list"):
        evaluate_answer(
            question="How does fetch_item work?",
            file_path="src/cache.py",
            function_name="fetch_item",
            start_line=SAMPLE_START_LINE,
            end_line=SAMPLE_END_LINE,
            function_source=SAMPLE_SOURCE,
            expected_points=[],
            candidate_answer="It caches values.",
            service=service,
        )
    assert service.calls == []


def test_model_api_failure_raises_unavailable_error():
    def failing_handler(sys_prompt, user_prompt):
        raise RuntimeError("Upstream 503")

    service = FakeSarvamService(failing_handler)

    with pytest.raises(EvaluationServiceUnavailableError, match="unavailable"):
        evaluate_answer(
            question="How does fetch_item handle cache misses?",
            file_path="src/cache.py",
            function_name="fetch_item",
            start_line=SAMPLE_START_LINE,
            end_line=SAMPLE_END_LINE,
            function_source=SAMPLE_SOURCE,
            expected_points=EXPECTED_POINTS,
            candidate_answer="It calls loader and caches the result.",
            service=service,
        )


def test_prompt_forbids_leaking_ids_and_rubric_in_all_public_fields():
    lower_prompt = EVALUATION_SYSTEM_PROMPT.lower()
    for field_name in (
        "strengths",
        "improvements",
        "false_claims.claim",
        "false_claims.explanation",
        "overall_feedback",
    ):
        assert field_name in lower_prompt
    assert "never reveal internal expected-point ids" in lower_prompt


def test_public_evaluation_sanitizes_internal_ids_in_overall_feedback():
    internal = _validate(make_model_output())
    internal["overall_feedback"] = "You covered p0 well but missed p1 completely."

    public = to_public_evaluation(internal, expected_points=EXPECTED_POINTS)

    assert "p0" not in public["overall_feedback"].lower()
    assert "p1" not in public["overall_feedback"].lower()
    assert "point_reviews" not in public
    assert "p0" in internal["overall_feedback"]  # original untouched


def test_public_evaluation_sanitizes_internal_ids_in_strengths_and_improvements():
    internal = _validate(make_model_output())
    internal["strengths"] = [
        "Clear explanation of cache lookup.",
        "Successfully satisfied point p0.",
        "Also matched P0 accurately.",
    ]
    internal["improvements"] = [
        "Clarify how cache misses are stored.",
        "Address p1 directly.",
    ]

    public = to_public_evaluation(internal, expected_points=EXPECTED_POINTS)

    assert "Clear explanation of cache lookup." in public["strengths"]
    assert "Clarify how cache misses are stored." in public["improvements"]
    assert "p0" not in json.dumps(public).lower()
    assert "p1" not in json.dumps(public).lower()
    assert "point_reviews" not in public
    # Duplicate fallback entries are deduplicated.
    assert len(public["strengths"]) == 2
    assert len(public["improvements"]) == 2


def test_public_evaluation_sanitizes_internal_ids_in_false_claims():
    internal = _validate(
        make_model_output(
            false_claims=[
                {
                    "claim": "Claim contradicts p0 behaviour.",
                    "explanation": "Unlike p1, line 24 writes into the cache.",
                    "source_lines": [24],
                }
            ]
        )
    )

    public = to_public_evaluation(internal, expected_points=EXPECTED_POINTS)

    assert "p0" not in public["false_claims"][0]["claim"].lower()
    assert "p1" not in public["false_claims"][0]["explanation"].lower()
    assert public["false_claims"][0]["source_lines"] == [24]
    assert "point_reviews" not in public


def test_public_evaluation_blocks_verbatim_expected_point_text():
    internal = _validate(make_model_output())
    rubric_p0 = EXPECTED_POINTS[0]["text"]
    rubric_p1 = EXPECTED_POINTS[1]["text"]
    internal["overall_feedback"] = f"The answer should state: {rubric_p0}"
    internal["improvements"] = [f"Next time include: {rubric_p1.upper()}"]
    internal["strengths"] = ["Good grasp of cache lookup semantics."]

    public = to_public_evaluation(internal, expected_points=EXPECTED_POINTS)

    assert rubric_p0.lower() not in public["overall_feedback"].lower()
    assert rubric_p1.lower() not in json.dumps(public["improvements"]).lower()
    assert public["strengths"] == ["Good grasp of cache lookup semantics."]
    assert "point_reviews" not in public


def test_public_evaluation_preserves_safe_technical_feedback():
    internal = _validate(
        make_model_output(
            false_claims=[
                {
                    "claim": "The cache is cleared on every lookup.",
                    "explanation": "Line 22 returns cache[key] without mutating the dictionary.",
                    "source_lines": [22],
                }
            ]
        )
    )

    public = to_public_evaluation(internal, expected_points=EXPECTED_POINTS)

    assert public["strengths"] == ["Clear explanation of cache lookup."]
    assert public["improvements"] == ["Mention when loader is invoked."]
    assert public["overall_feedback"] == "Solid technical explanation."
    assert public["false_claims"] == internal["false_claims"]
    assert "point_reviews" not in public

def test_incomplete_evaluation_retries_and_succeeds():
    incomplete = make_model_output()
    incomplete["point_reviews"] = [incomplete["point_reviews"][0]]

    complete = make_model_output()

    responses = iter([
        json.dumps(incomplete),
        json.dumps(complete),
    ])

    service = FakeSarvamService(
        lambda sys_prompt, user_prompt: next(responses)
    )

    result = evaluate_answer(
        question="How does fetch_item handle cache hits and misses?",
        file_path="src/cache.py",
        function_name="fetch_item",
        start_line=SAMPLE_START_LINE,
        end_line=SAMPLE_END_LINE,
        function_source=SAMPLE_SOURCE,
        expected_points=EXPECTED_POINTS,
        candidate_answer="It returns cached values or loads and stores missing ones.",
        service=service,
    )

    assert result["score"] == 100
    assert len(result["point_reviews"]) == 2
    assert len(service.calls) == 2
    assert "incomplete" in service.calls[1][1].lower()
    assert "p1" in service.calls[1][1]


def test_incomplete_evaluation_retry_still_fails():
    incomplete = make_model_output()
    incomplete["point_reviews"] = [incomplete["point_reviews"][0]]

    service = FakeSarvamService(
        lambda sys_prompt, user_prompt: json.dumps(incomplete)
    )

    with pytest.raises(
        AnswerEvaluationError,
        match="Missing point review",
    ):
        evaluate_answer(
            question="How does fetch_item handle cache hits and misses?",
            file_path="src/cache.py",
            function_name="fetch_item",
            start_line=SAMPLE_START_LINE,
            end_line=SAMPLE_END_LINE,
            function_source=SAMPLE_SOURCE,
            expected_points=EXPECTED_POINTS,
            candidate_answer="It returns cached values.",
            service=service,
        )

    assert len(service.calls) == 2
