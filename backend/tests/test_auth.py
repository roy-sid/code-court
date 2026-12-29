import os

from fastapi.testclient import TestClient

from app.main import app
from app.services.trial_service import trial_manager
from app.services.trial_store import SqlTrialStore, metadata


def test_accounts_and_cross_user_access(tmp_path, monkeypatch):
    store = SqlTrialStore(os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path}/a.db"))
    metadata.drop_all(store.engine)
    metadata.create_all(store.engine)
    monkeypatch.setattr(trial_manager, "_store", store)
    client = TestClient(app)
    assert client.get("/api/v1/auth/me").status_code == 401

    def signup(email):
        body = {"email": email, "password": "password123"}
        reply = client.post("/api/v1/auth/register", json=body)
        assert "HttpOnly" in reply.headers["set-cookie"] and "token" not in reply.json()
        client.cookies.clear()
        return {"Cookie": f"cc_session={reply.cookies['cc_session']}", "X-Requested-With": "code-court"}

    a, b = signup("a@x.io"), signup("b@x.io")
    fns = [{"file_path": "a.py", "line": i, "end_line": i, "name": "f", "source": "x"}
           for i in (1, 2, 3)]
    trial = trial_manager.create_trial("o/r", fns)
    trial_manager.set_owner(trial, _user(a))
    url = f"/api/v1/trials/{trial.trial_id}/question"
    assert client.post(url, headers=b).status_code == 404
    assert client.post(url).status_code == 403  # no CSRF header
    bad = {"email": "a@x.io", "password": "wrongpassword"}
    assert client.post("/api/v1/auth/login", json=bad).status_code == 401
    trial.rounds = []
    from app.services.trial_store import save_card
    save_card(store.engine, trial, {"score": 40, "passed": False, "mastery": 4,
                                    "study_topics": ["t"]})
    listing = client.get("/api/v1/report-cards", headers=a).json()
    assert listing["stats"]["total"] == 1 and listing["items"][0]["status"] == "Pending"
    assert client.get("/api/v1/report-cards", headers=b).json()["items"] == []
    plan = f"/api/v1/report-cards/{trial.trial_id}/plan"
    assert client.patch(plan, headers=b, json={"hours": 24}).status_code == 404
    client.patch(plan, headers=a, json={"hours": 24, "done": ["t", "other"]})
    card = client.get("/api/v1/report-cards", headers=a).json()["items"][0]
    assert card["status"] == "Active" and card["done"] == ["t"]
    client.post("/api/v1/auth/logout", headers=a)
    assert client.get("/api/v1/auth/me", headers=a).status_code == 401


def _user(headers):
    from starlette.requests import Request

    from app.api.auth import current_user
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return current_user(Request({"type": "http", "method": "POST", "headers": raw}))
