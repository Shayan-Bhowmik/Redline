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
from redline.models import Delivery, Job
from redline.worker import HANDLERS

SECRET = "test-webhook-secret"


REVIEW_FIELDS = {
    "installation_id": 42,
    "repo": "Shayan-Bhowmik/redline-sandbox",
    "repo_id": 1111111,
    "account": "Shayan-Bhowmik",
    "pr_number": 7,
    "head_sha": "6dcb09b5b57875f334f61aebed695e2e4193db5e",
    "base_sha": "9049f1265b7d61be4a8904a9a27120d2064dab3b",
}


def pr_payload(action: str = "opened", sender: str = "octocat") -> dict[str, Any]:
    return {
        "action": action,
        "sender": {"login": sender},
        "installation": {"id": REVIEW_FIELDS["installation_id"]},
        "repository": {
            "full_name": REVIEW_FIELDS["repo"],
            "id": REVIEW_FIELDS["repo_id"],
            "owner": {"login": REVIEW_FIELDS["account"]},
        },
        "pull_request": {
            "draft": False,
            "number": REVIEW_FIELDS["pr_number"],
            "head": {"sha": REVIEW_FIELDS["head_sha"]},
            "base": {"sha": REVIEW_FIELDS["base_sha"]},
        },
    }


def pr_body(action: str = "opened", sender: str = "octocat") -> bytes:
    return json.dumps(pr_payload(action, sender)).encode()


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


def jobs(factory: sessionmaker[Session]) -> list[Job]:
    with session_scope(factory) as session:
        return list(session.scalars(select(Job)))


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
    assert len(jobs(migrated_factory)) == 1  # the replay added no second job
    assert "duplicate ignored" in caplog.text


def test_accepted_delivery_enqueues_review_without_running_it(
    migrated_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[dict[str, Any]] = []
    monkeypatch.setitem(HANDLERS, "review", ran.append)
    assert post(BODY, sign(BODY)) == 202
    [job] = jobs(migrated_factory)
    assert (job.kind, job.status, job.attempts, job.payload) == (
        "review",
        "pending",
        0,
        {**REVIEW_FIELDS, "delivery_id": DELIVERY},
    )
    assert ran == []  # the webhook only enqueues; the worker does the work


def test_payload_without_review_fields_ignored(
    migrated_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    payload = pr_payload()
    del payload["installation"]
    body = json.dumps(payload).encode()
    assert post(body, sign(body)) == 200
    assert "reason=pull request payload lacks review fields" in caplog.text
    assert jobs(migrated_factory) == []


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
    event: str,
    body: bytes,
    caplog: pytest.LogCaptureFixture,
    migrated_factory: sessionmaker[Session],
) -> None:
    caplog.set_level(logging.INFO, logger="redline.webhook")
    assert post(body, sign(body), event=event) == 200
    assert jobs(migrated_factory) == []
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


def test_startup_deletes_old_deliveries(
    migrated_factory: sessionmaker[Session], valid_settings: dict[str, str]
) -> None:
    with session_scope(migrated_factory) as session:
        old = datetime.now(UTC) - timedelta(days=8)
        session.add(Delivery(delivery_id="old", event="pull_request", received_at=old))
    with TestClient(app):  # entering the client runs the lifespan startup
        pass
    assert stored(migrated_factory) == 0


def test_startup_survives_cleanup_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    valid_settings: dict[str, str],
) -> None:
    from redline.db import session_factory

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'unmigrated.db'}")
    session_factory.cache_clear()
    with TestClient(app) as started:  # no tables: cleanup fails, app still starts
        assert started.get("/webhook").status_code == 405
    assert "delivery cleanup failed" in caplog.text
    assert "review cleanup failed" in caplog.text


def add_review_jobs(factory: sessionmaker[Session], repo: str, count: int, age: timedelta) -> None:
    created = datetime.now(UTC) - age
    with session_scope(factory) as session:
        for _ in range(count):
            session.add(
                Job(kind="review", payload={"repo": repo}, run_after=created, created_at=created)
            )


def test_daily_review_cap_per_repository(
    migrated_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    from redline.jobs import MAX_REVIEWS_PER_DAY

    caplog.set_level(logging.INFO, logger="redline.webhook")
    repo = str(REVIEW_FIELDS["repo"])
    add_review_jobs(migrated_factory, repo, 10, timedelta(hours=25))  # yesterday: not counted
    add_review_jobs(migrated_factory, "someone/else", 40, timedelta(hours=1))  # other repo
    add_review_jobs(migrated_factory, repo, MAX_REVIEWS_PER_DAY - 1, timedelta(hours=23))
    assert post(BODY, sign(BODY), delivery="d-last") == 202  # the 30th review of the day
    assert post(BODY, sign(BODY), delivery="d-over") == 200  # the 31st is not queued
    assert len(jobs(migrated_factory)) == 10 + 40 + MAX_REVIEWS_PER_DAY
    assert f"delivery=d-over reason=daily review cap (30) reached repo={repo}" in caplog.text
    assert stored(migrated_factory) == 2  # recorded, so a replay is still caught
