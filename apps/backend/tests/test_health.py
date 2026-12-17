"""P6-01: the liveness endpoint used by the Docker health check and Render."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_factory
from redline.main import app


def test_health_answers_without_auth_or_database() -> None:
    # No lifespan (no `with`): no database, no worker; /health must still answer.
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_stays_out_of_the_api_schema() -> None:
    assert "/health" not in app.openapi()["paths"]


def test_health_db_runs_a_query(migrated_factory: sessionmaker[Session]) -> None:
    response = TestClient(app).get("/health/db")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "/health/db" not in app.openapi()["paths"]


def test_health_db_reports_an_outage_without_details(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A database that refuses connections; the password must not reach the response or logs.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:hunter2-secret@127.0.0.1:1/db")
    session_factory.cache_clear()
    try:
        response = TestClient(app).get("/health/db")
    finally:
        session_factory.cache_clear()
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert "hunter2" not in caplog.text and "127.0.0.1" not in caplog.text
    assert "database health check failed: OperationalError" in caplog.text
