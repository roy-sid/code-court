import json
import os

from app.services.trial_service import TrialManager
from app.services.trial_store import SqlTrialStore, metadata, report_cards, users


def test_three_answers_write_one_report_card(tmp_path):
    store = SqlTrialStore(os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path}/r.db"))
    metadata.drop_all(store.engine)
    metadata.create_all(store.engine)
    with store.engine.begin() as db:
        db.execute(users.insert().values(id="u", email="u@x.io", password_hash="-"))
    fns = [{"file_path": "a.py", "line": i, "end_line": i, "name": "f", "source": "x"}
           for i in (1, 2, 3)]

    def generator(path, function, **_):
        line = function["line"]
        return {"file_path": path, "line_range": {"start": line, "end": line},
                "question": {"question": f"Why does line {line} exist?",
                             "category": "tradeoff", "difficulty": "easy"},
                "expected_points": [{"id": "p1", "text": "Because.", "lines": [line]}]}

    def evaluator(**_):
        return {"score": 100, "verdict": "correct", "strengths": [], "improvements": [],
                "false_claims": [], "overall_feedback": "Good.", "point_reviews": []}

    manager = TrialManager(store=store)
    trial = manager.create_trial("o/r", fns)
    manager.set_owner(trial, "u")
    for _ in range(3):
        question = manager.generate_next_question(trial.trial_id, generator=generator)
        args = (trial.trial_id, question["question_id"], "answer")
        first = manager.submit_answer(*args, evaluator=evaluator)
    assert manager.submit_answer(*args, evaluator=evaluator) == first
    with store.engine.connect() as db:
        rows = db.execute(report_cards.select()).all()
    assert len(rows) == 1 and len(json.loads(rows[0].data)["questions"]) == 3
