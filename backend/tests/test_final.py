from fastapi.testclient import TestClient

from app.api import auth
from app.api.cases import concept_progress
from app.main import app
from app.services.trial_service import TrialManager
from app.services.trial_store import SqlTrialStore, metadata, preparation_jobs


def test_preparation_resumes_after_restart_without_regenerating(tmp_path):
    url = f"sqlite:///{tmp_path}/j.db"
    store = SqlTrialStore(url)
    metadata.create_all(store.engine)
    fns = [{"file_path": "a.py", "line": i, "end_line": i, "name": "f", "source": f"x={i}"}
           for i in (1, 2, 3)]
    asked = []

    def generator(path, fn, **_):
        asked.append(fn["line"])
        return {"file_path": path, "line_range": {"start": fn["line"], "end": fn["line"]},
                "question": {"question": f"Why {fn['line']}?", "category": "failure", "difficulty": "easy"},
                "expected_points": [{"id": "p0", "text": "t", "lines": [fn["line"]]}]}

    first = TrialManager(store=store)
    trial = first.create_trial("o/r", fns)
    trial.job_id = "j1"
    store.set_job("j1", repo="o/r", stage="generating", trial_id=trial.trial_id)
    first._save(trial)
    first.prepare(trial.trial_id, generator=generator)
    second = TrialManager(store=SqlTrialStore(url))
    for _ in range(2):
        state = second.prepare(trial.trial_id, generator=generator)
    assert state["stage"] == "ready" and asked == [1, 2, 3]
    with store.engine.connect() as db:
        assert db.execute(preparation_jobs.select()).one().stage == "ready"


def test_concepts_are_compared_only_on_shared_evidence():
    def card(*points):
        return {"questions": [{"file": "a.py", "points": [
            {"text": t, "code": [c], "status": s} for t, c, s in points]}]}

    result = concept_progress(card(("a", "x", "missing"), ("b", "y", "partial")),
                              card(("new", "x", "covered")))
    assert [r["status"] for r in result] == ["improved", "not retested"]


def test_email_must_be_verified_when_email_is_configured(tmp_path, monkeypatch):
    store = SqlTrialStore(f"sqlite:///{tmp_path}/v.db")
    metadata.create_all(store.engine)
    monkeypatch.setattr(auth.trial_manager, "_store", store)
    for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "APP_URL"):
        monkeypatch.setenv(name, "x.invalid")
    sent = []
    monkeypatch.setattr(auth, "send_email", lambda to, link, subject="": sent.append(link))
    auth._attempts.clear()
    client = TestClient(app)
    body = {"email": "v@x.io", "password": "password123"}
    reply = client.post("/api/v1/auth/register", json=body)
    assert reply.json()["verify"] and "set-cookie" not in reply.headers
    assert "set-cookie" not in client.post("/api/v1/auth/login", json=body).headers
    token = {"token": sent[-1].split("#verify=")[1]}
    assert client.post("/api/v1/auth/verify", json=token).status_code == 200
    assert client.post("/api/v1/auth/verify", json=token).status_code == 400
    assert "set-cookie" in client.post("/api/v1/auth/login", json=body).headers
