from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_ask_endpoint_removed():
    response = client.post(
        "/api/v1/ask",
        json={"question": "What is a decorator?"},
    )

    assert response.status_code == 404
