from app.services.function_selector import assign_importance
from app.services.question_service import build_question_prompt
from app.services.report_service import build_report
from app.services.trial_service import TrialManager


def test_snapshot_is_read_only_and_hides_rubric():
    manager = TrialManager()
    fns = [{"file_path": "a.py", "line": i, "end_line": i, "name": "f", "source": "x"}
           for i in (1, 2, 3)]
    trial = manager.create_trial("o/r", fns)
    state = manager.snapshot(trial.trial_id)
    assert state["stage"] == "ready" and state["question"] is None
    assert "expected_points" not in str(state) and trial.rounds == []


def test_importance_uses_call_sites():
    fns = [{"name": n, "score": 1} for n in ("rare", "used")]
    ranked = assign_importance(fns, {"a.py": "def rare(): used()\ndef used(): used()"})
    assert ranked[0]["name"] == "used" and ranked[0]["importance"] == "important"


def test_retrial_focus_reaches_prompt():
    fn = {"name": "f", "line": 1, "end_line": 1, "source": "def f(): pass", "focus": "MISSED"}
    assert "MISSED" in build_question_prompt("a.py", fn)


def test_report_breakdowns():
    r = build_report([{"score": 100, "improvements": [], "strengths": ["s"]},
                      {"score": 0, "improvements": ["w"], "strengths": []}],
                     ["critical", "advanced"], ["failure", "failure"], ["a", "b"])
    assert r["by_category"] == {"failure": 50} and r["by_importance"]["critical"] == 100
    assert r["strengths"] == ["s"] and r["weaknesses"] == ["w"]
