import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.services.answer_evaluation_service import (
    AnswerEvaluationError,
    EvaluationServiceUnavailableError,
)
from app.services.question_service import NoValidQuestionError
from app.services.repository_service import RepositoryError
from app.services.trial_service import TrialManager, TrialStage

client = TestClient(app)


SAMPLE_REPO_FILES = {
    "src/calc.py": "\n".join(
        [
            "def divide(a, b):",
            "    if b == 0:",
            "        raise ValueError('zero')",
            "    return a / b",
            "",
            "def clamp(x, low, high):",
            "    if x < low:",
            "        return low",
            "    if x > high:",
            "        return high",
            "    return x",
            "",
            "def safe_get(items, idx):",
            "    if idx < 0 or idx >= len(items):",
            "        return None",
            "    return items[idx]",
            "",
            "def normalize(values):",
            "    total = sum(values)",
            "    if total == 0:",
            "        return [0 for _ in values]",
            "    return [v / total for v in values]",
        ]
    )
}


def make_generated_result(file_path: str, function: dict) -> dict:
    return {
        "file_path": file_path,
        "line_range": {
            "start": function["line"],
            "end": function["end_line"],
        },
        "question": {
            "question": f"What happens on an edge-case input to {function['name']}?",
            "category": "edge_case",
            "difficulty": "medium",
            "evidence_line": function["line"] + 1,
        },
        "evidence": {
            "line": function["line"] + 1,
            "quote": function["source"].splitlines()[1].strip(),
        },
        "expected_points": [
            {
                "id": "p0",
                "text": "Private expected concept 1.",
                "lines": [function["line"] + 1],
            },
            {
                "id": "p1",
                "text": "Private expected concept 2.",
                "lines": [function["line"] + 2],
            },
        ],
        "answer_key_validation": {
            "accepted": True,
            "answerable": True,
            "points": [
                {"id": "p0", "supported": True, "reason": "Supported."},
                {"id": "p1", "supported": True, "reason": "Supported."},
            ],
        },
    }


@pytest.fixture
def isolated_manager(monkeypatch):
    current_time = [datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)]
    manager = TrialManager(clock=lambda: current_time[0])
    monkeypatch.setattr(routes, "trial_manager", manager)
    return manager, current_time


def _mock_repo(monkeypatch, files=None, error=None):
    async def fake_fetch(url: str):
        if error is not None:
            raise error
        return SAMPLE_REPO_FILES if files is None else files

    monkeypatch.setattr(routes, "fetch_github_repository", fake_fetch)


def make_evaluation_result(
    *,
    score: int = 75,
    verdict: str = "partially_correct",
) -> dict:
    return {
        "point_reviews": [
            {
                "point_id": "p0",
                "status": "covered",
                "reason": "Covered private concept 1.",
            },
            {
                "point_id": "p1",
                "status": "partial",
                "reason": "Partially covered private concept 2.",
            },
        ],
        "false_claims": [],
        "strengths": ["Correctly explained the primary branch."],
        "improvements": ["Clarify the secondary branch."],
        "overall_feedback": "Good foundation with one missing detail.",
        "score": score,
        "verdict": verdict,
    }


def _mock_generate_and_evaluate(monkeypatch, eval_result=None):
    monkeypatch.setattr(
        routes,
        "generate_question",
        lambda fp, fn, fallback_candidates=None: make_generated_result(fp, fn),
    )
    monkeypatch.setattr(
        routes,
        "evaluate_answer",
        lambda **kwargs: make_evaluation_result() if eval_result is None else eval_result,
    )


def _create_sample_trial(monkeypatch) -> dict:
    _mock_repo(monkeypatch)
    response = client.post(
        "/api/v1/trials",
        json={"repo_url": "https://github.com/octocat/hello-world.git"},
    )
    assert response.status_code == 201
    return response.json()


def test_create_trial_success(monkeypatch, isolated_manager):
    _mock_repo(monkeypatch)

    response = client.post(
        "/api/v1/trials",
        json={"repo_url": "https://github.com/octocat/hello-world.git"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["repo"] == "octocat/hello-world"
    assert body["candidate_count"] == 4
    assert isinstance(body["trial_id"], str) and body["trial_id"]


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://github.com/owner/repo",
        "https://gitlab.com/owner/repo",
        "https://github.com/only-owner",
        "not-a-url",
    ],
)
def test_create_trial_invalid_github_url(bad_url, isolated_manager):
    response = client.post("/api/v1/trials", json={"repo_url": bad_url})

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "BAD_REPO"
    assert body["retryable"] is False


def test_create_trial_private_or_missing_repo(monkeypatch, isolated_manager):
    _mock_repo(
        monkeypatch,
        error=RepositoryError("Repository not found or not public."),
    )

    response = client.post(
        "/api/v1/trials",
        json={"repo_url": "https://github.com/octocat/private-repo"},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REPO"


def test_create_trial_no_eligible_python_files(monkeypatch, isolated_manager):
    _mock_repo(
        monkeypatch,
        error=RepositoryError("No eligible Python source files found."),
    )

    response = client.post(
        "/api/v1/trials",
        json={"repo_url": "https://github.com/octocat/docs-only"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "NO_PYTHON"


def test_create_trial_no_eligible_python_functions(monkeypatch, isolated_manager):
    _mock_repo(monkeypatch, files={"src/constants.py": "ANSWER = 42\n"})

    response = client.post(
        "/api/v1/trials",
        json={"repo_url": "https://github.com/octocat/constants-only"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "NO_PYTHON"


def test_generate_question_success_hides_private_fields(monkeypatch, isolated_manager):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]

    def fake_generate(file_path, function, fallback_candidates=None):
        assert fallback_candidates is not None
        assert len(fallback_candidates) <= 1  # max 2 candidates per request
        return make_generated_result(file_path, function)

    monkeypatch.setattr(routes, "generate_question", fake_generate)

    response = client.post(f"/api/v1/trials/{trial_id}/question")

    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {
        "question_id",
        "number",
        "question",
        "category",
        "difficulty",
        "file",
        "function",
        "start_line",
        "end_line",
        "source",
    }
    assert body["number"] == 1
    assert "expected_points" not in body
    assert "answer_key_validation" not in body
    assert "def " in body["source"]

    # Backend retains private expected points in the trial round.
    stored_trial = manager.get_trial(trial_id)
    assert stored_trial.stage == TrialStage.AWAITING_ANSWER
    assert len(stored_trial.rounds) == 1
    assert len(stored_trial.rounds[0].private_question["expected_points"]) == 2
    assert stored_trial.rounds[0].answer is None
    assert stored_trial.rounds[0].result is None


def test_generate_question_failure_no_valid_question(monkeypatch, isolated_manager):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]

    def failing_generate(file_path, function, fallback_candidates=None):
        raise NoValidQuestionError("NO_VALID_QUESTION: failed")

    monkeypatch.setattr(routes, "generate_question", failing_generate)

    response = client.post(f"/api/v1/trials/{trial_id}/question")

    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "NO_VALID_QUESTION"
    assert body["retryable"] is True
    assert manager.get_trial(trial_id).stage == TrialStage.READY


def test_generate_question_sarvam_unavailable(monkeypatch, isolated_manager):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]

    def unavailable_generate(file_path, function, fallback_candidates=None):
        raise RuntimeError("SARVAM_API_KEY is not configured.")

    monkeypatch.setattr(routes, "generate_question", unavailable_generate)

    response = client.post(f"/api/v1/trials/{trial_id}/question")

    assert response.status_code == 502
    body = response.json()
    assert body["code"] == "SARVAM_UNAVAILABLE"
    assert "SARVAM_API_KEY" not in body["message"]
    assert manager.get_trial(trial_id).stage == TrialStage.READY


def test_question_request_in_wrong_stage(monkeypatch, isolated_manager):
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    monkeypatch.setattr(routes, "generate_question", lambda fp, fn, fallback_candidates=None: make_generated_result(fp, fn))

    first = client.post(f"/api/v1/trials/{trial_id}/question")
    assert first.status_code == 200

    second = client.post(f"/api/v1/trials/{trial_id}/question")
    assert second.status_code == 409
    assert second.json()["code"] == "WRONG_STAGE"


def test_answer_submission_in_wrong_stage(monkeypatch, isolated_manager):
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]

    response = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": "nonexistent", "answer": "Some explanation"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "WRONG_STAGE"


def test_answer_submission_stale_question_id(monkeypatch, isolated_manager):
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    _mock_generate_and_evaluate(monkeypatch)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    a1 = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "First answer"},
    )
    assert a1.status_code == 200

    q2 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    assert q2["function"] != q1["function"]

    stale = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "Stale answer"},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "WRONG_STAGE"


@pytest.mark.parametrize("bad_answer", ["", "   \n\t  "])
def test_empty_answer_rejected(bad_answer, monkeypatch, isolated_manager):
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    _mock_generate_and_evaluate(monkeypatch)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    response = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": bad_answer},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_ANSWER"


def test_duplicate_answer_submission_rejected(monkeypatch, isolated_manager):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    _mock_generate_and_evaluate(monkeypatch)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    first = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "My explanation."},
    )
    assert first.status_code == 200

    duplicate = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "Second try."},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "WRONG_STAGE"
    assert manager.get_trial(trial_id).rounds[0].answer == "My explanation."


def test_three_question_limit_and_no_function_reuse(monkeypatch, isolated_manager):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    _mock_generate_and_evaluate(monkeypatch)

    seen_functions = []
    for expected_round in (1, 2, 3):
        q_resp = client.post(f"/api/v1/trials/{trial_id}/question")
        assert q_resp.status_code == 200
        q_body = q_resp.json()
        assert q_body["number"] == expected_round
        seen_functions.append(q_body["function"])

        a_resp = client.post(
            f"/api/v1/trials/{trial_id}/answer",
            json={
                "question_id": q_body["question_id"],
                "answer": f"Answer for round {expected_round}",
            },
        )
        assert a_resp.status_code == 200
        a_body = a_resp.json()
        assert a_body["question_id"] == q_body["question_id"]
        assert a_body["answer_received"] is True
        assert a_body["evaluation_status"] == "completed"
        assert a_body["round_number"] == expected_round
        assert a_body["trial_finished"] is (expected_round == 3)
        assert a_body["evaluation"]["score"] == 75
        assert a_body["evaluation"]["verdict"] == "partially_correct"
        assert "point_reviews" not in a_body["evaluation"]
        assert "expected_points" not in a_body

        stored_round = manager.get_trial(trial_id).rounds[expected_round - 1]
        assert stored_round.result is not None
        assert stored_round.result["score"] == 75
        assert len(stored_round.result["point_reviews"]) == 2

    assert len(set(seen_functions)) == 3
    assert manager.get_trial(trial_id).stage == TrialStage.FINISHED

    fourth = client.post(f"/api/v1/trials/{trial_id}/question")
    assert fourth.status_code == 409
    assert fourth.json()["code"] == "WRONG_STAGE"


def test_failed_evaluation_preserves_answer_and_allows_retry(monkeypatch, isolated_manager):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    monkeypatch.setattr(
        routes,
        "generate_question",
        lambda fp, fn, fallback_candidates=None: make_generated_result(fp, fn),
    )

    calls = []

    def flaky_evaluate(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise AnswerEvaluationError("raw internal parse failure details")
        return make_evaluation_result(score=100, verdict="correct")

    monkeypatch.setattr(routes, "evaluate_answer", flaky_evaluate)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    failed = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "Preserved answer."},
    )

    assert failed.status_code == 502
    assert failed.json()["code"] == "EVALUATION_FAILED"
    assert failed.json()["retryable"] is True
    assert "raw internal parse failure" not in failed.json()["message"]

    stored_trial = manager.get_trial(trial_id)
    original_question_id = q1["question_id"]
    original_next_candidate = stored_trial.next_candidate
    original_expected_points = [
        dict(point) for point in stored_trial.rounds[0].private_question["expected_points"]
    ]

    assert stored_trial.stage == TrialStage.AWAITING_ANSWER
    assert stored_trial.rounds[0].question_id == original_question_id
    assert stored_trial.rounds[0].answer == "Preserved answer."
    assert stored_trial.rounds[0].result is None
    assert stored_trial.next_candidate == original_next_candidate
    assert stored_trial.rounds[0].private_question["expected_points"] == original_expected_points

    # Cannot generate another question while evaluation is pending retry.
    next_q = client.post(f"/api/v1/trials/{trial_id}/question")
    assert next_q.status_code == 409
    assert next_q.json()["code"] == "WRONG_STAGE"

    # Cannot overwrite the preserved answer with a different answer.
    overwrite = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "Different answer."},
    )
    assert overwrite.status_code == 409
    assert overwrite.json()["code"] == "WRONG_STAGE"
    assert stored_trial.rounds[0].answer == "Preserved answer."

    # Retrying with the preserved answer re-evaluates the same question.
    retried = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "Preserved answer."},
    )
    assert retried.status_code == 200
    assert retried.json()["evaluation"]["score"] == 100
    assert retried.json()["evaluation"]["verdict"] == "correct"
    assert stored_trial.stage == TrialStage.JUDGED
    assert stored_trial.rounds[0].question_id == original_question_id
    assert stored_trial.rounds[0].result["score"] == 100
    assert stored_trial.next_candidate == original_next_candidate
    assert stored_trial.rounds[0].private_question["expected_points"] == original_expected_points
    assert len(calls) == 2
    assert calls[0]["question"] == calls[1]["question"]
    assert calls[1]["candidate_answer"] == "Preserved answer."


def test_unexpected_exception_restores_stage_releases_lock_and_allows_retry(
    monkeypatch,
    isolated_manager,
):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    monkeypatch.setattr(
        routes,
        "generate_question",
        lambda fp, fn, fallback_candidates=None: make_generated_result(fp, fn),
    )

    calls = 0

    def exploding_then_ok(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise KeyError("unexpected internal error")
        return make_evaluation_result(score=80, verdict="correct")

    monkeypatch.setattr(routes, "evaluate_answer", exploding_then_ok)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    stored_trial = manager.get_trial(trial_id)
    next_candidate_before = stored_trial.next_candidate
    expected_points_before = [
        dict(point) for point in stored_trial.rounds[0].private_question["expected_points"]
    ]

    failed = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "Saved answer."},
    )
    assert failed.status_code == 502
    assert failed.json()["code"] == "SARVAM_UNAVAILABLE"
    assert "unexpected internal error" not in failed.json()["message"]

    assert stored_trial.stage == TrialStage.AWAITING_ANSWER
    assert not stored_trial.lock.locked()
    assert stored_trial.rounds[0].question_id == q1["question_id"]
    assert stored_trial.rounds[0].answer == "Saved answer."
    assert stored_trial.rounds[0].result is None
    assert stored_trial.next_candidate == next_candidate_before
    assert stored_trial.rounds[0].private_question["expected_points"] == expected_points_before

    retried = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "Saved answer."},
    )
    assert retried.status_code == 200
    assert retried.json()["evaluation"]["score"] == 80
    assert stored_trial.stage == TrialStage.JUDGED
    assert stored_trial.rounds[0].result["score"] == 80


def test_public_response_construction_failure_does_not_partially_commit(
    monkeypatch,
    isolated_manager,
):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    monkeypatch.setattr(
        routes,
        "generate_question",
        lambda fp, fn, fallback_candidates=None: make_generated_result(fp, fn),
    )

    calls = 0

    def malformed_then_valid(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            # Missing required keys so to_public_evaluation() fails.
            return {"score": 100}
        return make_evaluation_result(score=100, verdict="correct")

    monkeypatch.setattr(routes, "evaluate_answer", malformed_then_valid)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    stored_trial = manager.get_trial(trial_id)
    next_candidate_before = stored_trial.next_candidate
    expected_points_before = [
        dict(point) for point in stored_trial.rounds[0].private_question["expected_points"]
    ]

    failed = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "My preserved answer."},
    )
    assert failed.status_code == 502
    assert failed.json()["code"] == "EVALUATION_FAILED"
    assert failed.json()["retryable"] is True

    # Must not have partially committed result or stage.
    assert stored_trial.stage == TrialStage.AWAITING_ANSWER
    assert not stored_trial.lock.locked()
    assert stored_trial.rounds[0].result is None
    assert stored_trial.rounds[0].answer == "My preserved answer."
    assert stored_trial.rounds[0].question_id == q1["question_id"]
    assert stored_trial.next_candidate == next_candidate_before
    assert stored_trial.rounds[0].private_question["expected_points"] == expected_points_before

    retried = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "My preserved answer."},
    )
    assert retried.status_code == 200
    assert retried.json()["evaluation"]["score"] == 100
    assert stored_trial.stage == TrialStage.JUDGED
    assert stored_trial.rounds[0].result is not None


def test_metadata_lookup_failure_restores_stage_and_releases_lock(
    monkeypatch,
    isolated_manager,
):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    monkeypatch.setattr(
        routes,
        "generate_question",
        lambda fp, fn, fallback_candidates=None: make_generated_result(fp, fn),
    )

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    stored_trial = manager.get_trial(trial_id)
    saved_expected = stored_trial.rounds[0].private_question.pop("expected_points")

    failed = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "My answer."},
    )
    assert failed.status_code == 502
    assert failed.json()["code"] == "EVALUATION_FAILED"
    assert stored_trial.stage == TrialStage.AWAITING_ANSWER
    assert not stored_trial.lock.locked()
    assert stored_trial.rounds[0].result is None
    assert stored_trial.rounds[0].answer == "My answer."

    # Restore expected_points and confirm retry succeeds.
    stored_trial.rounds[0].private_question["expected_points"] = saved_expected
    monkeypatch.setattr(
        routes,
        "evaluate_answer",
        lambda **kwargs: make_evaluation_result(score=75, verdict="partially_correct"),
    )
    retried = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "My answer."},
    )
    assert retried.status_code == 200
    assert stored_trial.stage == TrialStage.JUDGED


def test_api_response_sanitizes_private_ids_and_rubric_text(
    monkeypatch,
    isolated_manager,
):
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]

    leaking_eval = make_evaluation_result(score=75, verdict="partially_correct")
    leaking_eval["overall_feedback"] = "Missed p1; rubric says Private expected concept 2."
    leaking_eval["strengths"] = ["Covered p0 cleanly.", "Solid edge-case reasoning."]
    leaking_eval["improvements"] = ["Mention p1.", "Discuss zero handling."]
    leaking_eval["false_claims"] = [
        {
            "claim": "Claims p0 never runs.",
            "explanation": "Contradicts p1 behaviour in the code.",
            "source_lines": [2],
        }
    ]

    _mock_generate_and_evaluate(monkeypatch, eval_result=leaking_eval)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    resp = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "My explanation."},
    )

    assert resp.status_code == 200
    body = resp.json()
    eval_body = body["evaluation"]
    serialized = str(eval_body).lower()
    assert "point_reviews" not in eval_body
    assert "expected_points" not in body
    assert "p0" not in serialized
    assert "p1" not in serialized
    assert "private expected concept 2" not in serialized
    assert "Solid edge-case reasoning." in eval_body["strengths"]
    assert "Discuss zero handling." in eval_body["improvements"]


def test_evaluation_sarvam_unavailable_restores_retryable_state(monkeypatch, isolated_manager):
    manager, _ = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    monkeypatch.setattr(
        routes,
        "generate_question",
        lambda fp, fn, fallback_candidates=None: make_generated_result(fp, fn),
    )

    def unavailable_evaluate(**kwargs):
        raise EvaluationServiceUnavailableError("secret api error")

    monkeypatch.setattr(routes, "evaluate_answer", unavailable_evaluate)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    resp = client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "My saved answer."},
    )

    assert resp.status_code == 502
    assert resp.json()["code"] == "SARVAM_UNAVAILABLE"
    assert resp.json()["retryable"] is True
    assert "secret" not in resp.json()["message"]
    assert manager.get_trial(trial_id).stage == TrialStage.AWAITING_ANSWER
    assert manager.get_trial(trial_id).rounds[0].answer == "My saved answer."
    assert manager.get_trial(trial_id).rounds[0].result is None


def test_concurrent_evaluation_returns_busy(monkeypatch, isolated_manager):
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    monkeypatch.setattr(
        routes,
        "generate_question",
        lambda fp, fn, fallback_candidates=None: make_generated_result(fp, fn),
    )

    entered = threading.Event()
    release = threading.Event()
    eval_calls = 0

    def slow_evaluate(**kwargs):
        nonlocal eval_calls
        eval_calls += 1
        entered.set()
        assert release.wait(timeout=5)
        return make_evaluation_result()

    monkeypatch.setattr(routes, "evaluate_answer", slow_evaluate)

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    first_result = {}

    def run_first():
        first_result["response"] = client.post(
            f"/api/v1/trials/{trial_id}/answer",
            json={"question_id": q1["question_id"], "answer": "My answer."},
        )

    worker = threading.Thread(target=run_first)
    worker.start()

    assert entered.wait(timeout=5)
    try:
        second_response = client.post(
            f"/api/v1/trials/{trial_id}/answer",
            json={"question_id": q1["question_id"], "answer": "My answer."},
        )
        assert second_response.status_code == 409
        assert second_response.json()["code"] == "BUSY"
        assert second_response.json()["retryable"] is True
    finally:
        release.set()
        worker.join(timeout=5)

    assert first_result["response"].status_code == 200
    assert eval_calls == 1


def test_trial_expiry_returns_404(monkeypatch, isolated_manager):
    manager, current_time = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]

    # Advance past 2-hour inactivity TTL.
    current_time[0] += timedelta(hours=2, seconds=1)

    response = client.post(f"/api/v1/trials/{trial_id}/question")
    assert response.status_code == 404
    assert response.json()["code"] == "TRIAL_NOT_FOUND"
    assert trial_id not in manager._trials


def test_expired_locked_trial_is_not_removed(monkeypatch, isolated_manager):
    manager, current_time = isolated_manager
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    trial = manager.get_trial(trial_id)

    assert trial.lock.acquire(blocking=False)
    try:
        current_time[0] += timedelta(hours=3)
        # Purge runs on unknown lookup; locked trial must remain intact.
        resp = client.post("/api/v1/trials/does-not-exist/question")
        assert resp.status_code == 404
        assert trial_id in manager._trials
    finally:
        trial.lock.release()


def test_max_active_trial_limit(monkeypatch, isolated_manager):
    _mock_repo(monkeypatch)
    manager, _ = isolated_manager
    manager._max_trials = 2

    r1 = client.post("/api/v1/trials", json={"repo_url": "https://github.com/octocat/r1"})
    r2 = client.post("/api/v1/trials", json={"repo_url": "https://github.com/octocat/r2"})
    assert r1.status_code == 201
    assert r2.status_code == 201

    r3 = client.post("/api/v1/trials", json={"repo_url": "https://github.com/octocat/r3"})
    assert r3.status_code == 429
    assert r3.json()["code"] == "LIMIT"


def test_concurrent_request_returns_busy(monkeypatch, isolated_manager):
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]

    entered = threading.Event()
    release = threading.Event()

    def slow_generate(file_path, function, fallback_candidates=None):
        entered.set()
        assert release.wait(timeout=5)
        return make_generated_result(file_path, function)

    monkeypatch.setattr(routes, "generate_question", slow_generate)

    first_result = {}

    def run_first():
        first_result["response"] = client.post(f"/api/v1/trials/{trial_id}/question")

    worker = threading.Thread(target=run_first)
    worker.start()

    assert entered.wait(timeout=5)
    try:
        second_response = client.post(f"/api/v1/trials/{trial_id}/question")
        assert second_response.status_code == 409
        assert second_response.json()["code"] == "BUSY"
        assert second_response.json()["retryable"] is True
    finally:
        release.set()
        worker.join(timeout=5)

    assert first_result["response"].status_code == 200


def test_fallback_candidate_not_reused_in_next_round(monkeypatch, isolated_manager):
    trial_data = _create_sample_trial(monkeypatch)
    trial_id = trial_data["trial_id"]
    calls = []

    def generate_using_fallback_first(file_path, function, fallback_candidates=None):
        calls.append((function["name"], [c["name"] for c in (fallback_candidates or [])]))
        if len(calls) == 1 and fallback_candidates:
            chosen = fallback_candidates[0]
            return make_generated_result(chosen["file_path"], chosen)
        return make_generated_result(file_path, function)

    monkeypatch.setattr(routes, "generate_question", generate_using_fallback_first)
    monkeypatch.setattr(routes, "evaluate_answer", lambda **kwargs: make_evaluation_result())

    q1 = client.post(f"/api/v1/trials/{trial_id}/question").json()
    client.post(
        f"/api/v1/trials/{trial_id}/answer",
        json={"question_id": q1["question_id"], "answer": "Round 1 answer"},
    )
    q2 = client.post(f"/api/v1/trials/{trial_id}/question").json()

    assert q1["function"] != q2["function"]
    assert q1["function"] not in [calls[1][0], *calls[1][1]]
