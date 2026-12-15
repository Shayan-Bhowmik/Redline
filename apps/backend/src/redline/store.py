"""Saving posted reviews for the dashboard, and deleting old ones (FR-33)."""

import os
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from redline import analysis
from redline.db import session_scope
from redline.models import Finding, Installation, Repository, Review, UsageDaily

DEFAULT_RETENTION_DAYS = 90


def save_review(
    job: Mapping[str, Any],
    findings: Sequence[analysis.Finding],
    github_review_id: int | None,
    duration_ms: int,
    factory: sessionmaker[Session] | None = None,
    now: datetime | None = None,
) -> bool:
    """Store a posted review, all its findings and the day's usage in one transaction.

    Returns False if this commit's review is already stored (a replay); then nothing changes,
    so usage is never counted twice. Finding messages are redacted by the analyzers (FR-19).
    """
    now = now or datetime.now(UTC)
    counts = dict(Counter(f.severity.value for f in findings))
    try:
        with session_scope(factory) as session:
            installation = upsert_installation(session, job["installation_id"], job["account"], now)
            repository = upsert_repository(session, job["repo_id"], job["repo"], installation.id)
            review = Review(
                repository_id=repository.id,
                pr_number=job["pr_number"],
                head_sha=job["head_sha"],
                status="posted",
                counts=counts,
                duration_ms=duration_ms,
                github_review_id=github_review_id,
                created_at=now,
            )
            session.add(review)
            session.flush()  # a replay fails here, on the unique (repo, PR, commit, run)
            session.add_all(
                Finding(
                    review_id=review.id,
                    file=f.path,
                    line=f.line,
                    rule_id=f.rule_id,
                    severity=f.severity.value,
                    message=f.message,
                    suggestion=f.suggestion,
                )
                for f in findings
            )
            _count_usage(session, installation.id, now.date(), counts)
    except IntegrityError:
        # shortcut: also catches two first-time inserts of the same installation or repository
        # racing; impossible with the one worker thread, revisit if workers run in parallel.
        return False
    return True


def upsert_installation(
    session: Session, github_id: int, account_login: str, now: datetime
) -> Installation:
    found = session.scalars(
        select(Installation).where(Installation.github_installation_id == github_id)
    ).one_or_none()
    if found is None:
        found = Installation(github_installation_id=github_id, created_at=now)
        session.add(found)
    found.account_login = account_login
    session.flush()
    return found


def upsert_repository(
    session: Session, github_id: int, full_name: str, installation_id: int
) -> Repository:
    found = session.scalars(
        select(Repository).where(Repository.github_repo_id == github_id)
    ).one_or_none()
    if found is None:
        found = Repository(github_repo_id=github_id)
        session.add(found)
    # The GitHub ID is stable; the name changes on rename and the installation on transfer.
    found.full_name, found.installation_id = full_name, installation_id
    session.flush()
    return found


def _count_usage(session: Session, installation_id: int, day: date, counts: dict[str, int]) -> None:
    usage = session.scalars(
        select(UsageDaily)
        .where(UsageDaily.installation_id == installation_id, UsageDaily.day == day)
        .with_for_update()
    ).one_or_none()
    if usage is None:
        usage = UsageDaily(installation_id=installation_id, day=day, review_count=0)
        session.add(usage)
    usage.review_count += 1
    # A new dict, so SQLAlchemy sees the JSON change.
    usage.findings_by_severity = dict(Counter(usage.findings_by_severity or {}) + Counter(counts))


def saved_settings(
    github_repo_id: int, factory: sessionmaker[Session] | None = None
) -> tuple[bool, dict[str, Any]] | None:
    """The dashboard's on/off switch and settings for a repository; None if never seen."""
    with session_scope(factory) as session:
        repo = session.scalars(
            select(Repository).where(Repository.github_repo_id == github_repo_id)
        ).one_or_none()
        return None if repo is None else (repo.enabled, dict(repo.settings))


def retention() -> timedelta:
    days = int(os.environ.get("REVIEW_RETENTION_DAYS") or DEFAULT_RETENTION_DAYS)
    if days < 1:
        raise ValueError("REVIEW_RETENTION_DAYS must be at least 1")
    return timedelta(days=days)


def delete_old_reviews(factory: sessionmaker[Session], now: datetime | None = None) -> int:
    """Delete reviews older than the retention window; their findings go with them (the
    foreign key cascades). Daily usage counters are kept: one small row per day."""
    cutoff = (now or datetime.now(UTC)) - retention()
    with session_scope(factory) as session:
        result = session.execute(delete(Review).where(Review.created_at < cutoff))
        return int(result.rowcount)  # type: ignore[attr-defined]
