"""P6-01: the liveness endpoint used by the Docker health check and Render."""

from fastapi.testclient import TestClient

from redline.main import app


def test_health_answers_without_auth_or_database() -> None:
    # No lifespan (no `with`): no database, no worker; /health must still answer.
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_stays_out_of_the_api_schema() -> None:
    assert "/health" not in app.openapi()["paths"]
