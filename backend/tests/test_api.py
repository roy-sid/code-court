
from fastapi.testclient import TestClient

from app.main import app
from app.api.routes import SarvamService

client = TestClient(app)


def test_health_check():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_ask_endpoint(monkeypatch):
    def mock_generate_response(self, prompt):
        return "A decorator wraps another function."

    monkeypatch.setattr(
        SarvamService,
        "generate_response",
        mock_generate_response,
    )

    response = client.post(
        "/api/v1/ask",
        json={"question": "What is a decorator?"},
    )

    assert response.status_code == 200
    assert response.json()["answer"] == (
        "A decorator wraps another function."
    )


def test_ask_endpoint_rejects_empty_question():
    response = client.post(
        "/api/v1/ask",
        json={"question": ""},
    )

    assert response.status_code == 422
