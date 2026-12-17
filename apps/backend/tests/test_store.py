"""P4-02: posted reviews are saved with their findings and usage, replays change nothing, and
old reviews are deleted. Runs on SQLite, and on Postgres when TEST_POSTGRES_URL is set."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from conftest import PullRequestState
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from test_comments import JOB, REVIEWS, mock_pull_request
from test_secrets import AWS_ID, added, scan

from redline import analysis
from redline.db import session_scope
from redline.github_app import API_URL, GitHubApp
from redline.main import app as web
from redline.models import Finding, Installation, Repository, Review, UsageDaily
from redline.store import delete_old_reviews, save_review

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
FINDINGS = [
    analysis.Finding.of("TF001", "infra/main.tf", 8, "SSH open to the internet"),
    analysis.Finding.of("TF001", "infra/db.tf", 3, "RDP open to the internet"),
    analysis.Finding.of("DKR002", "Dockerfile", 1, "Base image `python:latest`", "Pin a tag"),
]


def rows(factory: sessionmaker[Session], model: type) -> int:
    with session_scope(factory) as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


def usage(factory: sessionmaker[Session]) -> list[tuple[int, dict[str, int]]]:
    with session_scope(factory) as session:
        return [
            (u.review_count, u.findings_by_severity) for u in session.scalars(select(UsageDaily))
        ]


def test_review_saved_with_findings_and_counts(migrated_factory: sessionmaker[Session]) -> None:
    assert save_review(JOB, FINDINGS, 555, 1234, migrated_factory, NOW, summary="## Redline")
    with session_scope(migrated_factory) as session:
        review = session.scalars(select(Review)).one()
        assert review.summary == "## Redline"
        repo = session.get_one(Repository, review.repository_id)
        installation = session.get_one(Installation, repo.installation_id)
        findings = session.scalars(select(Finding).order_by(Finding.id)).all()
        assert (installation.github_installation_id, installation.account_login) == (42, "octo")
        assert (repo.github_repo_id, repo.full_name) == (9001, JOB["repo"])
        assert (review.pr_number, review.head_sha, review.run, review.status) == (
            9,
            "abc",
            1,
            "posted",
        )
        assert review.counts == {"critical": 2, "low": 1}
        assert (review.github_review_id, review.duration_ms) == (555, 1234)
        assert [(f.file, f.line, f.rule_id, f.severity, f.suggestion) for f in findings] == [
            ("infra/main.tf", 8, "TF001", "critical", None),
            ("infra/db.tf", 3, "TF001", "critical", None),
            ("Dockerfile", 1, "DKR002", "low", "Pin a tag"),
        ]
    assert usage(migrated_factory) == [(1, {"critical": 2, "low": 1})]


def test_replay_does_not_double_count(migrated_factory: sessionmaker[Session]) -> None:
    assert save_review(JOB, FINDINGS, 555, 10, migrated_factory, NOW)
    assert not save_review(JOB, FINDINGS, 555, 10, migrated_factory, NOW)  # same commit again
    assert (rows(migrated_factory, Review), rows(migrated_factory, Finding)) == (1, 3)
    assert usage(migrated_factory) == [(1, {"critical": 2, "low": 1})]
    # A new commit the same day adds to the day's counters.
    assert save_review({**JOB, "head_sha": "def"}, FINDINGS[:1], 556, 10, migrated_factory, NOW)
    assert usage(migrated_factory) == [(2, {"critical": 3, "low": 1})]
    assert rows(migrated_factory, Installation) == rows(migrated_factory, Repository) == 1


def test_renamed_repository_keeps_its_row(migrated_factory: sessionmaker[Session]) -> None:
    save_review(JOB, [], None, 10, migrated_factory, NOW)
    save_review({**JOB, "repo": "octo/renamed", "head_sha": "def"}, [], None, 10, migrated_factory)
    with session_scope(migrated_factory) as session:
        assert session.scalars(select(Repository.full_name)).all() == ["octo/renamed"]
        assert session.scalars(select(Review.counts)).all() == [{}, {}]  # clean reviews too


def test_stored_secret_finding_is_redacted(migrated_factory: sessionmaker[Session]) -> None:
    """FR-19: what the secrets analyzer reports, and so what is stored, never holds the key."""
    findings = scan(added("app/settings.py", f'AWS_KEY = "{AWS_ID}"'))
    assert findings
    save_review(JOB, findings, None, 10, migrated_factory, NOW)
    with session_scope(migrated_factory) as session:
        stored = session.scalars(select(Finding)).all()
        assert stored
        for f in stored:
            assert AWS_ID not in f.message
            assert AWS_ID not in (f.suggestion or "")
            assert AWS_ID[-6:] not in f.message  # no long tail of the key either


def test_cleanup_removes_reviews_past_the_retention_window(
    migrated_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    for days, sha in ((91, "old"), (89, "recent")):
        job = {**JOB, "head_sha": sha}
        save_review(job, FINDINGS, None, 10, migrated_factory, NOW - timedelta(days=days))
    assert delete_old_reviews(migrated_factory, NOW) == 1  # default window: 90 days
    with session_scope(migrated_factory) as session:
        assert session.scalars(select(Review.head_sha)).all() == ["recent"]
    assert rows(migrated_factory, Finding) == 3  # the old review's findings went with it
    assert sum(n for n, _ in usage(migrated_factory)) == 2  # daily counters are kept

    monkeypatch.setenv("REVIEW_RETENTION_DAYS", "30")
    assert delete_old_reviews(migrated_factory, NOW) == 1
    monkeypatch.setenv("REVIEW_RETENTION_DAYS", "0")
    with pytest.raises(ValueError, match="at least 1"):
        delete_old_reviews(migrated_factory, NOW)


def test_startup_deletes_old_reviews(
    migrated_factory: sessionmaker[Session], valid_settings: dict[str, str]
) -> None:
    save_review(JOB, FINDINGS, None, 10, migrated_factory, datetime.now(UTC) - timedelta(days=91))
    with TestClient(web):  # entering the client runs the lifespan startup
        pass
    assert (rows(migrated_factory, Review), rows(migrated_factory, Finding)) == (0, 0)


def test_worker_saves_once_when_a_retry_posts_again(
    github: tuple[GitHubApp, respx.MockRouter],
    pr_state: Callable[[int], PullRequestState],
    migrated_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """GitHub took the review but its list did not show it yet, so a retry posts again
    (P3-04's known gap): the stored review and the usage still count once."""
    from redline import worker

    app, router = github
    pr_state(9)  # GitHub lists no earlier review either time
    monkeypatch.setattr(worker, "github", lambda: app)
    mock_pull_request(router)
    router.get(f"{API_URL}/repos/{JOB['repo']}/contents/.redline.yml").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    route = router.post(REVIEWS).mock(return_value=httpx.Response(200, json={"id": 4}))
    caplog.set_level(logging.INFO, logger="redline.worker")

    worker.review({**JOB, "base_sha": "base"})
    worker.review({**JOB, "base_sha": "base"})

    assert route.call_count == 2
    assert "review already stored delivery=d-7" in caplog.text
    posted: dict[str, Any] = json.loads(route.calls[0].request.content)
    with session_scope(migrated_factory) as session:
        review = session.scalars(select(Review)).one()
        assert review.github_review_id == 4
        assert review.duration_ms is not None and review.duration_ms >= 0
        stored = session.scalars(select(Finding)).all()
        assert len(stored) >= len(posted["comments"])  # inline ones plus any summary-only
        assert sum(review.counts.values()) == len(stored)
    [(count, by_severity)] = usage(migrated_factory)
    assert (count, by_severity) == (1, review.counts)
