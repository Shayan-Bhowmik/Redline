"""Dashboard API for installations, repositories and their settings (FR-20, FR-21, FR-25).

Every query goes through the signed-in user's own links (user_installations,
user_repositories), so another tenant's rows are never found: they answer 404, not 403.
"""

import base64
import binascii
import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from redline.auth import current_user
from redline.config import MAX_CONFIG_BYTES, validate
from redline.db import session_factory, session_scope
from redline.jobs import MAX_REVIEWS_PER_DAY, reviews_today
from redline.models import (
    Finding,
    Installation,
    Job,
    Repository,
    Review,
    User,
    UserInstallation,
    UserRepository,
)

router = APIRouter()
SessionFactory = Annotated[sessionmaker[Session], Depends(session_factory)]
SignedIn = Annotated[User, Depends(current_user)]


class InstallationOut(BaseModel):
    id: int
    account_login: str
    status: str


class RepositoryOut(BaseModel):
    id: int
    full_name: str
    installation_id: int
    enabled: bool
    can_admin: bool  # may change the settings


class SettingsBody(BaseModel):
    enabled: bool
    settings: dict[str, Any]  # same keys as .redline.yml, checked by config.validate


@router.get("/installations")
def installations(user: SignedIn, factory: SessionFactory) -> list[InstallationOut]:
    with session_scope(factory) as session:
        rows = session.scalars(
            select(Installation)
            .join(UserInstallation, UserInstallation.installation_id == Installation.id)
            .where(UserInstallation.user_id == user.id)
            .order_by(Installation.account_login)
        )
        return [
            InstallationOut(id=i.id, account_login=i.account_login, status=i.status) for i in rows
        ]


@router.get("/repos")
def repositories(user: SignedIn, factory: SessionFactory) -> list[RepositoryOut]:
    with session_scope(factory) as session:
        rows = session.execute(
            select(Repository, UserRepository.can_admin)
            .join(UserRepository, UserRepository.repository_id == Repository.id)
            .where(UserRepository.user_id == user.id)
            .order_by(Repository.full_name)
        )
        return [
            RepositoryOut(
                id=r.id,
                full_name=r.full_name,
                installation_id=r.installation_id,
                enabled=r.enabled,
                can_admin=admin,
            )
            for r, admin in rows
        ]


def _own(session: Session, user: User, repo_id: int) -> tuple[Repository, bool]:
    """The user's repository and whether they administer it; 404 if they cannot see it."""
    row = session.execute(
        select(Repository, UserRepository.can_admin)
        .join(UserRepository, UserRepository.repository_id == Repository.id)
        .where(Repository.id == repo_id, UserRepository.user_id == user.id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "repository not found")
    return row[0], row[1]


@router.get("/repos/{repo_id}/settings")
def read_settings(repo_id: int, user: SignedIn, factory: SessionFactory) -> SettingsBody:
    with session_scope(factory) as session:
        repo, _ = _own(session, user, repo_id)
        return SettingsBody(enabled=repo.enabled, settings=repo.settings)


@router.put("/repos/{repo_id}/settings")
def update_settings(
    repo_id: int, body: SettingsBody, user: SignedIn, factory: SessionFactory
) -> SettingsBody:
    """Save the switch and settings; the next review uses them (a key in .redline.yml wins)."""
    if len(json.dumps(body.settings)) > MAX_CONFIG_BYTES:
        raise HTTPException(422, ["the settings are larger than 64 KB"])
    _, problems = validate(body.settings)
    if problems:
        raise HTTPException(422, problems)
    with session_scope(factory) as session:
        repo, admin = _own(session, user, repo_id)
        if not admin:
            raise HTTPException(403, "only repository admins can change Redline's settings")
        repo.enabled, repo.settings = body.enabled, body.settings
        return SettingsBody(enabled=repo.enabled, settings=repo.settings)


class ReviewOut(BaseModel):
    id: int
    repository_id: int
    pr_number: int
    head_sha: str
    run: int  # 1 for the webhook's review; each rerun of the same commit adds one
    status: str
    counts: dict[str, int]  # findings by severity
    duration_ms: int | None
    github_review_id: int | None
    created_at: datetime


class ReviewPage(BaseModel):
    items: list[ReviewOut]
    next_cursor: str | None  # pass back as `cursor` for the next page; None on the last


class FindingOut(BaseModel):
    id: int
    file: str
    line: int | None
    rule_id: str
    severity: str
    message: str
    suggestion: str | None
    resolved_in_review_id: int | None


class ReviewDetail(ReviewOut):
    full_name: str
    findings: list[FindingOut]


def _out(review: Review) -> dict[str, Any]:
    created = review.created_at
    return {
        "id": review.id,
        "repository_id": review.repository_id,
        "pr_number": review.pr_number,
        "head_sha": review.head_sha,
        "run": review.run,
        "status": review.status,
        "counts": review.counts,
        "duration_ms": review.duration_ms,
        "github_review_id": review.github_review_id,
        "created_at": created if created.tzinfo else created.replace(tzinfo=UTC),  # SQLite
    }


def _cursor(review: Review) -> str:
    raw = f"{review.created_at.isoformat()}|{review.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _position(cursor: str) -> tuple[datetime, int]:
    try:
        created, _, review_id = base64.urlsafe_b64decode(cursor).decode().partition("|")
        return datetime.fromisoformat(created), int(review_id)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(400, "invalid cursor") from exc


@router.get("/repos/{repo_id}/reviews")
def list_reviews(
    repo_id: int,
    user: SignedIn,
    factory: SessionFactory,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
    pr: Annotated[int | None, Query(ge=1)] = None,
    status: Literal["pending", "posted", "failed"] | None = None,
) -> ReviewPage:
    """Newest first. The cursor is the last row's (created_at, id), so rows added meanwhile
    never shift a page: nothing is repeated or skipped."""
    with session_scope(factory) as session:
        _own(session, user, repo_id)
        query = select(Review).where(Review.repository_id == repo_id)
        if pr is not None:
            query = query.where(Review.pr_number == pr)
        if status is not None:
            query = query.where(Review.status == status)
        if cursor is not None:
            query = query.where(tuple_(Review.created_at, Review.id) < _position(cursor))
        rows = list(
            session.scalars(
                query.order_by(Review.created_at.desc(), Review.id.desc()).limit(limit + 1)
            )
        )
        page = rows[:limit]
        return ReviewPage(
            items=[ReviewOut(**_out(r)) for r in page],
            next_cursor=_cursor(page[-1]) if len(rows) > limit else None,
        )


def _own_review(session: Session, user: User, review_id: int) -> tuple[Review, Repository, bool]:
    """The review, its repository and whether the user administers it; 404 if they cannot
    see the repository."""
    row = session.execute(
        select(Review, Repository, UserRepository.can_admin)
        .join(Repository, Repository.id == Review.repository_id)
        .join(UserRepository, UserRepository.repository_id == Repository.id)
        .where(Review.id == review_id, UserRepository.user_id == user.id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "review not found")
    return row[0], row[1], row[2]


@router.get("/reviews/{review_id}")
def review_detail(review_id: int, user: SignedIn, factory: SessionFactory) -> ReviewDetail:
    with session_scope(factory) as session:
        review, repo, _ = _own_review(session, user, review_id)
        findings = session.scalars(
            select(Finding).where(Finding.review_id == review.id).order_by(Finding.id)
        )  # stored most severe first
        return ReviewDetail(
            **_out(review),
            full_name=repo.full_name,
            findings=[
                FindingOut(
                    id=f.id,
                    file=f.file,
                    line=f.line,
                    rule_id=f.rule_id,
                    severity=f.severity,
                    message=f.message,
                    suggestion=f.suggestion,
                    resolved_in_review_id=f.resolved_in_review_id,
                )
                for f in findings
            ],
        )


@router.post("/reviews/{review_id}/rerun", status_code=202)
def rerun(review_id: int, user: SignedIn, factory: SessionFactory) -> ReviewOut:
    """Review the same commit again (FR-27). The new record is created now, as the next run and
    pending, in the same transaction as its job; the worker posts and completes it."""
    now = datetime.now(UTC)
    with session_scope(factory) as session:
        review, repo, admin = _own_review(session, user, review_id)
        if not admin:
            raise HTTPException(403, "only repository admins can rerun reviews")
        if not repo.enabled:
            raise HTTPException(409, "Redline is turned off for this repository")
        installation = session.get_one(Installation, repo.installation_id)
    if reviews_today(factory, repo.full_name, now) >= MAX_REVIEWS_PER_DAY:
        raise HTTPException(429, f"daily review cap ({MAX_REVIEWS_PER_DAY}) reached")
    try:
        with session_scope(factory) as session:
            latest = session.scalar(
                select(func.max(Review.run)).where(
                    Review.repository_id == repo.id,
                    Review.pr_number == review.pr_number,
                    Review.head_sha == review.head_sha,
                )
            )
            new = Review(
                repository_id=repo.id,
                pr_number=review.pr_number,
                head_sha=review.head_sha,
                run=(latest or 0) + 1,
                status="pending",
                created_at=now,
            )
            session.add(new)
            session.flush()  # two reruns at once: the unique (repo, PR, commit, run) stops one
            payload = {
                "installation_id": installation.github_installation_id,
                "account": installation.account_login,
                "repo": repo.full_name,
                "repo_id": repo.github_repo_id,
                "pr_number": review.pr_number,
                "head_sha": review.head_sha,
                "review_id": new.id,
                "delivery_id": f"rerun-{new.id}",  # for the worker's logs
            }
            session.add(Job(kind="review", payload=payload, run_after=now, created_at=now))
            return ReviewOut(**_out(new))
    except IntegrityError as exc:
        raise HTTPException(409, "a rerun of this commit was just requested") from exc
