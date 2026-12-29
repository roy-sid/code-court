import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.api import auth
from app.main import app
from app.services.function_selector import assign_importance
from app.services.trial_service import TrialManager
from app.services.trial_store import SqlTrialStore, metadata, password_resets


def test_importance_follows_purpose_not_branches():
    fns = [{"name": "pad", "file_path": "utils.py", "source": "if a:\n if b:\n  if c: pass"},
           {"name": "check_password", "file_path": "auth.py", "source": "return a == b"}]
    ranked = assign_importance(fns, {})
    assert [c["importance"] for c in ranked] == ["critical", "advanced"]
    assert ranked[0]["name"] == "check_password"


def test_second_question_needs_new_evidence():
    source = "def f(a):\n    if a:\n        return 1\n    return 2"
    manager = TrialManager()
    fns = [{"file_path": "a.py", "line": i, "end_line": i + 3, "name": "f", "source": source}
           for i in (1, 10, 20)]
    trial = manager.create_trial("o/r", fns)
    manager.configure(trial, count=4, difficulty=None, question_type="mixed", mode="standard")
    calls = []

    def generator(path, fn, **_):
        calls.append(fn)
        second = bool(fn.get("pass"))
        return {"file_path": path, "line_range": {"start": fn["line"], "end": fn["end_line"]},
                "question": {"question": "When is two returned instead?" if second
                             else f"Explain branch {fn['line']}", "category": "failure",
                             "difficulty": "easy"},
                "expected_points": [{"id": "p0", "text": "t",
                                     "lines": [fn["line"] + (3 if second else 1)]}]}

    for _ in range(4):
        manager.prepare(trial.trial_id, generator=generator)
    assert len(trial.bank) == 4 and calls[-1]["pass"] == 1


def test_reset_is_single_use_and_ends_sessions(tmp_path, monkeypatch):
    store = SqlTrialStore(f"sqlite:///{tmp_path}/p.db")
    metadata.create_all(store.engine)
    monkeypatch.setattr(auth.trial_manager, "_store", store)
    sent = []
    monkeypatch.setattr(auth, "send_email", lambda to, link: sent.append(link))
    auth._attempts.clear()
    client = TestClient(app)
    body = {"email": "r@x.io", "password": "password123"}
    token = client.post("/api/v1/auth/register", json=body).cookies["cc_session"]
    client.cookies.clear()
    assert client.post("/api/v1/auth/forgot", json={"email": "no@x.io"}).json() == {"ok": True}
    client.post("/api/v1/auth/forgot", json={"email": "r@x.io"})
    reset = {"token": sent[0].split("#reset=")[1], "password": "newpassword1"}
    assert client.post("/api/v1/auth/reset", json=reset).status_code == 200
    assert client.post("/api/v1/auth/reset", json=reset).status_code == 400
    headers = {"Cookie": f"cc_session={token}"}
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert client.post("/api/v1/auth/login", json={**body, "password": "newpassword1"}).status_code == 200
    with store.engine.connect() as db:
        assert db.execute(sa.select(password_resets)).all() == []
