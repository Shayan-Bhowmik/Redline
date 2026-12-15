"""End to end, offline: a signed webhook goes through the queue, worker, analyzers and posting,
with GitHub's side replayed from a run recorded on the sandbox (scripts/record_e2e.py)."""

import hashlib
import hmac
import importlib.util
import json
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from conftest import BACKEND, BOT_SLUG, SANDBOX, TOKEN_URL
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_comments import contents_response

from redline import worker
from redline.db import session_scope
from redline.github_app import API_URL, GitHubApp, make_http
from redline.main import app as web
from redline.models import Job, Review

RECORDINGS = sorted((BACKEND / "tests" / "fixtures" / "e2e").glob("*.json"))
SECRET = "test-webhook-secret"
spec = importlib.util.spec_from_file_location("record_e2e", BACKEND / "scripts" / "record_e2e.py")
assert spec and spec.loader
record_e2e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(record_e2e)


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch, migrated_factory: sessionmaker[Session]) -> None:
    """Only this machine's names resolve, so any call to the internet fails the test. The test
    database may be a local Postgres (CI reaches it as localhost)."""
    resolve = socket.getaddrinfo

    def local_only(host: object, *args: Any, **kwargs: Any) -> Any:
        if host not in ("localhost", "127.0.0.1", "::1"):
            raise OSError(f"network access blocked in this test: {host}")
        return resolve(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", local_only)
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("GITHUB_APP_SLUG", BOT_SLUG)


def replay(
    recording: dict[str, Any],
    private_key: str,
    factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    """Deliver the pull request's webhook, run the queued job, and return the posted review."""
    repo, pr = recording["repo"], recording["pr"]
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()

    def recorded(request: httpx.Request) -> httpx.Response:
        key = request.url.raw_path.decode()
        assert key in recording["responses"], f"not recorded: GET {key}"
        hit = recording["responses"][key]
        headers = {"link": hit["link"]} if hit["link"] else None
        return httpx.Response(hit["status"], json=hit["json"], headers=headers)

    with respx.mock(assert_all_mocked=True) as router, make_http() as http:
        router.post(TOKEN_URL).respond(201, json={"token": "ghs_test", "expires_at": expires})
        router.get(f"{API_URL}/repos/{repo}/pulls/{pr}/reviews").respond(200, json=[])
        threads = {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}
        router.post(f"{API_URL}/graphql").respond(
            200, json={"data": {"repository": {"pullRequest": {"reviewThreads": threads}}}}
        )
        posted = router.post(f"{API_URL}/repos/{repo}/pulls/{pr}/reviews").respond(
            200, json={"id": 1}
        )
        router.get(url__startswith=API_URL).mock(side_effect=recorded)
        monkeypatch.setattr(worker, "github", lambda: GitHubApp("Iv23liTEST", private_key, http))

        body = json.dumps(
            {
                "action": "synchronize",
                "sender": {"login": "octocat"},
                "installation": {"id": 42},
                "repository": {"full_name": repo, "id": 9001, "owner": {"login": "octo"}},
                "pull_request": {
                    "draft": False,
                    "number": pr,
                    "head": {"sha": recording["head_sha"]},
                    "base": {"sha": recording["base_sha"]},
                },
            }
        ).encode()
        signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        response = TestClient(web).post(
            "/webhook",
            content=body,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": "e2e-replay",
                "X-Hub-Signature-256": signature,
            },
        )
        assert response.status_code == 202
        assert worker.run_once(factory)
        with session_scope(factory) as session:
            job = session.scalars(select(Job)).one()
            assert (job.status, job.last_error) == ("done", None)
            stored = session.scalars(select(Review)).one()  # saved for the dashboard (P4-02)
            assert (stored.status, stored.github_review_id) == ("posted", 1)
            assert (stored.pr_number, stored.head_sha) == (pr, recording["head_sha"])
        assert posted.call_count == 1
        review: dict[str, Any] = json.loads(posted.calls.last.request.content)
        return review


def assert_matches(review: dict[str, Any], recording: dict[str, Any]) -> None:
    expected = recording["review"]
    assert (review["event"], review["commit_id"]) == ("COMMENT", recording["head_sha"])
    assert review["body"] == expected["body"]
    comments = sorted(review["comments"], key=lambda c: (c["path"], c["line"], c["body"]))
    assert comments == expected["comments"]


def test_internet_names_do_not_resolve() -> None:
    with pytest.raises(OSError, match="blocked"):
        socket.getaddrinfo("api.github.com", 443)
    assert socket.getaddrinfo("localhost", 5432)


def test_a_recorded_run_exists() -> None:
    assert RECORDINGS, "record a sandbox run first: see docs/end-to-end.md"


@pytest.mark.parametrize("path", RECORDINGS, ids=lambda p: p.stem)
def test_recorded_run_replays_offline(
    path: Path,
    private_key: str,
    migrated_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The offline run posts exactly the review Redline posted on GitHub."""
    recording = json.loads(path.read_text(encoding="utf-8"))
    assert_matches(replay(recording, private_key, migrated_factory, monkeypatch), recording)


def test_recorder_round_trip(
    private_key: str,
    migrated_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The recorder saves what the replay needs, and nothing that identifies or authorizes."""
    tf = 'resource "aws_security_group" "ssh" {\n  ingress {\n    from_port = 22\n'
    tf += '    to_port = 22\n    protocol = "tcp"\n    cidr_blocks = ["0.0.0.0/0"]\n  }\n}\n'
    patch = "@@ -0,0 +1,8 @@\n" + "".join(f"+{line}\n" for line in tf.splitlines())
    leak = "https://raw.githubusercontent.com/x?token=SECRET-DOWNLOAD-TOKEN"
    files = [
        {"filename": "main.tf", "status": "added", "additions": 8, "deletions": 0,
         "patch": patch, "blob_url": leak},
        {"filename": "yarn.lock", "status": "added", "additions": 1, "deletions": 0,
         "patch": "@@ -0,0 +1 @@\n+x\n", "raw_url": leak},
    ]  # fmt: skip
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    head = "a" * 40
    with respx.mock(assert_all_mocked=True) as router, make_http() as http:
        router.post(TOKEN_URL).respond(201, json={"token": "ghs_test", "expires_at": expires})
        router.get(f"{API_URL}/repos/{SANDBOX}/installation").respond(200, json={"id": 42})
        router.get(f"{API_URL}/repos/{SANDBOX}/pulls/3").respond(
            200, json={"head": {"sha": head}, "base": {"sha": "b" * 40}}
        )
        router.get(f"{API_URL}/repos/{SANDBOX}/pulls/3/files").respond(200, json=files)
        router.get(f"{API_URL}/repos/{SANDBOX}/contents/.redline.yml").respond(
            404, json={"message": "Not Found", "documentation_url": leak}
        )
        router.get(f"{API_URL}/repos/{SANDBOX}/contents/main.tf").respond(
            200, json=contents_response(tf) | {"download_url": leak}
        )
        # What GitHub returns once Redline has posted: read here as the expected review.
        comment = {"path": "main.tf", "line": 6, "side": "RIGHT", "position": 6, "user": {}}
        router.get(f"{API_URL}/repos/{SANDBOX}/pulls/3/reviews").respond(
            200,
            json=[
                {"id": 7, "user": {"login": "someone"}, "commit_id": head, "body": "lgtm"},
                {"id": 8, "user": {"login": f"{BOT_SLUG}[bot]"}, "commit_id": head, "body": "S"},
            ],
        )
        router.get(f"{API_URL}/repos/{SANDBOX}/pulls/3/comments").respond(
            200,
            json=[
                comment | {"body": "C", "pull_request_review_id": 8},
                comment | {"body": "other review", "pull_request_review_id": 7},
            ],
        )
        recording = record_e2e.record(GitHubApp("Iv23liTEST", private_key, http), http, SANDBOX, 3)

    saved = json.dumps(recording)
    assert "SECRET-DOWNLOAD-TOKEN" not in saved and "ghs_test" not in saved
    assert sorted(recording["responses"]) == [
        f"/repos/{SANDBOX}/contents/.redline.yml?ref={'b' * 40}",
        f"/repos/{SANDBOX}/contents/main.tf?ref={head}",  # no text fetched for the lockfile
        f"/repos/{SANDBOX}/pulls/3/files?per_page=100",
    ]
    assert recording["review"] == {
        "body": "S",
        "comments": [{"path": "main.tf", "line": 6, "side": "RIGHT", "body": "C"}],
    }

    review = replay(recording, private_key, migrated_factory, monkeypatch)
    assert [(c["path"], c["line"]) for c in review["comments"]] == [("main.tf", 6)]
    assert "TF001" in review["comments"][0]["body"]
    assert "`yarn.lock`: lockfile" in review["body"]
    # The replay is strict: a recording that differs from what Redline posts fails.
    with pytest.raises(AssertionError):
        assert_matches(review, recording)
