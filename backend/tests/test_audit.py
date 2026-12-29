import json
import multiprocessing as mp
import os
import time

import pytest

from app.api import auth, cases
from app.services.trial_service import TrialError, TrialManager
from app.services.trial_store import SqlTrialStore, metadata, report_cards, users

PG = os.getenv("TEST_DATABASE_URL", "")
FNS = [{"file_path": "a.py", "line": i, "end_line": i, "name": "f", "source": f"x={i}"}
       for i in (1, 2, 3)]


def generator(path, fn, **_):
    return {"file_path": path, "line_range": {"start": fn["line"], "end": fn["end_line"]},
            "question": {"question": f"Why {fn['line']}?", "category": "failure", "difficulty": "easy"},
            "expected_points": [{"id": "p0", "text": "t", "lines": [fn["line"]]}]}


def evaluator(**_):
    time.sleep(1)
    return {"score": 0, "verdict": "incorrect", "strengths": [], "improvements": ["i"],
            "false_claims": [], "overall_feedback": "f",
            "point_reviews": [{"point_id": "p0", "status": "missing"}]}


def setup(url):
    store = SqlTrialStore(url)
    metadata.drop_all(store.engine)
    metadata.create_all(store.engine)
    with store.engine.begin() as db:
        db.execute(users.insert().values(id="u", email="u@x.io", password_hash="-"))
    manager = TrialManager(store=store)
    trial = manager.create_trial("o/r", FNS)
    manager.set_owner(trial, "u")
    return store, manager, trial


def cards(store):
    with store.engine.connect() as db:
        return [json.loads(r.data) for r in db.execute(report_cards.select())]


def test_final_round_concepts_are_recorded(tmp_path):
    store, manager, trial = setup(f"sqlite:///{tmp_path}/a.db")
    for _ in range(3):
        q = manager.generate_next_question(trial.trial_id, generator=generator)
        manager.submit_answer(trial.trial_id, q["question_id"], "a", evaluator=evaluator)
    assert [x["missed"] for x in cards(store)[0]["questions"]] == [["t"]] * 3


def test_stale_worker_cannot_overwrite(tmp_path):
    store, manager, trial = setup(f"sqlite:///{tmp_path}/b.db")
    held = manager._acquire_trial(trial.trial_id)
    store.release(trial.trial_id, manager._tokens[trial.trial_id])  # lease lost
    assert store.claim(trial.trial_id)  # someone else takes over
    with pytest.raises(TrialError):
        manager._save(held)


def test_deadline_can_be_missed_without_ever_being_read():
    assert "Deadline missed" in cases.NEXT["Pending"]


def test_email_failure_is_contained(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "x")
    assert auth._smtp_incomplete()
    auth.send_email("a@x.io", "link")  # must not raise


def _claim(url, trial_id, queue):
    queue.put(bool(SqlTrialStore(url).claim(trial_id)))


def _answer(url, trial_id, question_id, queue):
    try:
        TrialManager(store=SqlTrialStore(url)).submit_answer(
            trial_id, question_id, "a", evaluator=evaluator)
        queue.put("ok")
    except TrialError as exc:
        queue.put(exc.code)


def _race(target, args, count):
    context = mp.get_context("spawn")
    queue = context.Queue()
    workers = [context.Process(target=target, args=(*args, queue)) for _ in range(count)]
    for w in workers:
        w.start()
    results = [queue.get(timeout=60) for _ in workers]
    for w in workers:
        w.join(timeout=10)
    return results


@pytest.mark.skipif(not PG.startswith("postgresql"), reason="needs PostgreSQL")
def test_processes_race_for_one_lease_and_one_final_answer():
    store, manager, trial = setup(PG)
    assert sum(_race(_claim, (PG, trial.trial_id), 6)) == 1
    store, manager, trial = setup(PG)
    for n in range(3):
        q = manager.generate_next_question(trial.trial_id, generator=generator)
        if n < 2:
            manager.submit_answer(trial.trial_id, q["question_id"], "a", evaluator=evaluator)
    results = _race(_answer, (PG, trial.trial_id, q["question_id"]), 3)
    # One grades; others are told to wait or get the same stored verdict.
    assert "ok" in results and set(results) <= {"ok", "BUSY"}
    assert len(cards(store)) == 1


def test_analysis_crash_marks_the_job_failed(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.api import routes
    from app.main import app
    from app.services.trial_store import preparation_jobs

    store = SqlTrialStore(f"sqlite:///{tmp_path}/j.db")
    metadata.create_all(store.engine)
    monkeypatch.setattr(routes.trial_manager, "_store", store)
    app.dependency_overrides[routes.current_user] = lambda: None

    async def fetch(_url):
        return {"a.py": "x = 1"}

    def boom(_files):
        raise RuntimeError("boom")

    monkeypatch.setattr(routes, "fetch_github_repository", fetch)
    monkeypatch.setattr(routes, "analyse_repository", boom)
    try:
        TestClient(app, raise_server_exceptions=False).post(
            "/api/v1/trials", json={"repo_url": "https://github.com/o/r"})
    finally:
        app.dependency_overrides.clear()
    with store.engine.connect() as db:
        assert db.execute(preparation_jobs.select()).one().stage == "failed"
