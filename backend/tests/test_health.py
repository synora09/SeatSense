"""Smoke tests for Milestone 0 backend environment."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint() -> None:
    """Verify the FastAPI health endpoint responds with 200 OK."""
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "seatsense-backend"}
