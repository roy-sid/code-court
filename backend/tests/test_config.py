import pytest

from app.services.report_service import build_report
from app.services.trial_service import TrialError, TrialManager

FNS = [{"file_path": "a.py", "line": i, "end_line": i, "name": "f", "source": "x"} for i in range(1, 6)]


def test_count_limits_and_third_degree():
    manager = TrialManager()
    with pytest.raises(TrialError):
        manager.configure(manager.create_trial("o/r", FNS), count=16, difficulty=None,
                          question_type="mixed", mode="standard")
    trial = manager.create_trial("o/r", FNS)
    manager.configure(trial, count=3, difficulty="hard", question_type="mixed", mode="third_degree")
    assert trial.count == 15


def test_critical_minimum():
    evaluations = [{"score": s, "improvements": []} for s in (40, 100, 100)]
    assert not build_report(evaluations, ["critical", "advanced", "advanced"])["passed"]
    assert build_report(evaluations, ["advanced"] * 3)["passed"]
