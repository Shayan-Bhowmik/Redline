import hashlib
import hmac
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_scope
from redline.main import app
from redline.models import Delivery

SECRET = "test-webhook-secret"
BODY = b'{"action": "opened"}'
DELIVERY = "72d3162e-cc78-11e3-81ab-4c9367dc0958"

client = TestClient(app)


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post(body: bytes, signature: str | None, delivery: str | None = DELIVERY) -> int:
    headers = {"X-GitHub-Event": "pull_request"}
    if delivery is not None:
        headers["X-GitHub-Delivery"] = delivery
    if signature is not None:
        headers["X-Hub-Signature-256"] = signature
    return int(client.post("/webhook", content=body, headers=headers).status_code)


def stored(factory: sessionmaker[Session]) -> int:
    with session_scope(factory) as session:
        return int(session.scalar(select(func.count()).select_from(Delivery)) or 0)


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch, migrated_factory: sessionmaker[Session]) -> None:
    # migrated_factory points DATABASE_URL at a fresh migrated database for every test.
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)


def test_valid_signature_accepted_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    assert post(BODY, sign(BODY)) == 202
    assert f"delivery={DELIVERY} event=pull_request" in caplog.text


def test_replayed_delivery_stored_once(
    migrated_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    assert post(BODY, sign(BODY)) == 202
    assert post(BODY, sign(BODY)) == 200
    assert stored(migrated_factory) == 1
    assert "duplicate ignored" in caplog.text


def test_unsigned_request_cannot_claim_a_delivery_id(
    migrated_factory: sessionmaker[Session],
) -> None:
    assert post(BODY, None) == 401
    assert stored(migrated_factory) == 0
    assert post(BODY, sign(BODY)) == 202  # the real delivery still gets through


def test_signed_request_without_delivery_id_rejected() -> None:
    assert post(BODY, sign(BODY), delivery=None) == 400


def test_oversized_delivery_id_rejected() -> None:
    assert post(BODY, sign(BODY), delivery="x" * 65) == 400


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


def test_startup_deletes_old_deliveries(migrated_factory: sessionmaker[Session]) -> None:
    with session_scope(migrated_factory) as session:
        old = datetime.now(UTC) - timedelta(days=8)
        session.add(Delivery(delivery_id="old", event="pull_request", received_at=old))
    with TestClient(app):  # entering the client runs the lifespan startup
        pass
    assert stored(migrated_factory) == 0


def test_startup_survives_cleanup_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from redline.db import session_factory

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'unmigrated.db'}")
    session_factory.cache_clear()
    with TestClient(app) as started:  # no tables: cleanup fails, app still starts
        assert started.get("/webhook").status_code == 405
    assert "delivery cleanup failed" in caplog.text
