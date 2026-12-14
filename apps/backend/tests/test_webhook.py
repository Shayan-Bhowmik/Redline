import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_scope
from redline.main import app
from redline.models import Delivery

SECRET = "test-webhook-secret"


def pr_body(action: str = "opened", sender: str = "octocat") -> bytes:
    payload = {"action": action, "sender": {"login": sender}, "pull_request": {"draft": False}}
    return json.dumps(payload).encode()


BODY = pr_body()
DELIVERY = "72d3162e-cc78-11e3-81ab-4c9367dc0958"

client = TestClient(app)


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post(
    body: bytes,
    signature: str | None,
    delivery: str | None = DELIVERY,
    event: str = "pull_request",
) -> int:
    headers = {"X-GitHub-Event": event}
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
    monkeypatch.setenv("GITHUB_APP_SLUG", "redline-gate-dev")


def test_valid_signature_accepted_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    assert post(BODY, sign(BODY)) == 202
    assert f"accepted for review delivery={DELIVERY} event=pull_request" in caplog.text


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


def test_unsigned_invalid_json_gets_401_not_a_parse_error() -> None:
    # The signature check runs first, so an unverified body never reaches the JSON parser.
    assert post(b"not json {", None) == 401


def test_signed_invalid_json_rejected_after_verification() -> None:
    body = b"not json {"
    assert post(body, sign(body)) == 400


def test_rejection_logs_never_contain_the_signature(caplog: pytest.LogCaptureFixture) -> None:
    signature = sign(BODY, secret="attacker-secret")
    post(BODY, signature)
    assert "bad signature" in caplog.text
    assert signature not in caplog.text


@pytest.mark.parametrize("name", ["GITHUB_WEBHOOK_SECRET", "GITHUB_APP_SLUG"])
def test_missing_config_fails_closed(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)
    assert post(BODY, sign(BODY)) == 500


@pytest.mark.parametrize(
    ("event", "body"),
    [
        ("push", BODY),
        ("ping", b'{"zen": "Keep it logically awesome."}'),
        ("pull_request", pr_body(action="closed")),
        ("pull_request", pr_body(action="labeled")),
    ],
)
def test_unsupported_events_return_200_and_do_nothing(
    event: str, body: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    assert post(body, sign(body), event=event) == 200
    assert "webhook ignored" in caplog.text
    assert "accepted for review" not in caplog.text


@pytest.mark.parametrize("action", ["opened", "synchronize", "reopened"])
def test_never_reacts_to_own_bot(action: str, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    body = pr_body(action=action, sender="redline-gate-dev[bot]")
    assert post(body, sign(body)) == 200
    assert "reason=sent by own bot" in caplog.text
    assert "accepted for review" not in caplog.text


def test_draft_pull_request_ignored(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    payload: dict[str, Any] = json.loads(BODY)
    payload["pull_request"]["draft"] = True
    body = json.dumps(payload).encode()
    assert post(body, sign(body)) == 200
    assert "reason=draft pull request" in caplog.text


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
