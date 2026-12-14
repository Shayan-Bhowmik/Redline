import logging

import pytest
from fastapi.testclient import TestClient

from redline.main import app

client = TestClient(app)


def test_webhook_logs_delivery_and_event(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    response = client.post(
        "/webhook",
        content=b'{"action": "opened"}',
        headers={
            "X-GitHub-Delivery": "72d3162e-cc78-11e3-81ab-4c9367dc0958",
            "X-GitHub-Event": "pull_request",
        },
    )
    assert response.status_code == 202
    assert "delivery=72d3162e-cc78-11e3-81ab-4c9367dc0958 event=pull_request" in caplog.text


def test_webhook_without_github_headers_still_accepted(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    response = client.post("/webhook", content=b"not json")
    assert response.status_code == 202
    assert "delivery=None event=None" in caplog.text


def test_webhook_rejects_get() -> None:
    assert client.get("/webhook").status_code == 405
