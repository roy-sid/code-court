from app.schemas.question import ExpectedPoint
from app.services.trial_service import TrialManager

FNS = [{"file_path": "a.py", "line": i, "end_line": i, "name": "f", "source": f"x={i}"}
       for i in (1, 2, 3)]


def _generator(difficulty):
    def generate(path, function, **_):
        line = function["line"]
        return {"file_path": path, "line_range": {"start": line, "end": line},
                "question": {"question": f"Why line {line}?", "category": "tradeoff",
                             "difficulty": difficulty},
                "expected_points": [{"id": "p0", "text": "t", "lines": [line]}]}
    return generate


def test_wrong_difficulty_is_never_asked():
    manager = TrialManager()
    trial = manager.create_trial("o/r", FNS)
    manager.configure(trial, count=3, difficulty="hard", question_type="mixed", mode="standard")
    try:
        manager.generate_next_question(trial.trial_id, generator=_generator("easy"))
    except Exception:
        pass
    assert trial.bank == [] and trial.rounds == []


def test_rubric_extras_are_optional():
    assert ExpectedPoint(id="p0", text="t", lines=[1]).accept == ""
