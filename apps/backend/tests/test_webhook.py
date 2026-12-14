import hashlib
import hmac
import logging

import pytest
from fastapi.testclient import TestClient

from redline.main import app

SECRET = "test-webhook-secret"
BODY = b'{"action": "opened"}'
DELIVERY = "72d3162e-cc78-11e3-81ab-4c9367dc0958"

client = TestClient(app)


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post(body: bytes, signature: str | None) -> int:
    headers = {"X-GitHub-Delivery": DELIVERY, "X-GitHub-Event": "pull_request"}
    if signature is not None:
        headers["X-Hub-Signature-256"] = signature
    return int(client.post("/webhook", content=body, headers=headers).status_code)


@pytest.fixture(autouse=True)
def webhook_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)


def test_valid_signature_accepted_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    assert post(BODY, sign(BODY)) == 202
    assert f"delivery={DELIVERY} event=pull_request" in caplog.text


def test_forged_signature_rejected() -> None:
    assert post(BODY, sign(BODY, secret="attacker-secret")) == 401


def test_missing_signature_rejected() -> None:
    assert post(BODY, None) == 401


def test_tampered_body_rejected() -> None:
    assert post(b'{"action": "closed"}', sign(BODY)) == 401


def test_invalid_json_with_valid_signature_is_not_parsed() -> None:
    # Proves the endpoint never parses the body: malformed JSON still gets 202 when signed.
    body = b"not json {"
    assert post(body, sign(body)) == 202


def test_rejection_logs_never_contain_the_signature(caplog: pytest.LogCaptureFixture) -> None:
    signature = sign(BODY, secret="attacker-secret")
    post(BODY, signature)
    assert "bad signature" in caplog.text
    assert signature not in caplog.text


def test_unset_secret_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET")
    assert post(BODY, sign(BODY)) == 500


def test_webhook_rejects_get() -> None:
    assert client.get("/webhook").status_code == 405
