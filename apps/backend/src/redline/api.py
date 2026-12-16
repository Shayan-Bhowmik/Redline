"""Dashboard API for installations, repositories and their settings (FR-20, FR-21, FR-25).

Every query goes through the signed-in user's own links (user_installations,
user_repositories), so another tenant's rows are never found: they answer 404, not 403.
"""

import base64
import binascii
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Select, func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from redline import worker
from redline.analyzers.secrets import mask_secrets
from redline.auth import current_user
from redline.config import MAX_CONFIG_BYTES, validate
from redline.db import session_factory, session_scope
from redline.github_app import GitHubApp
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
from redline.pr_files import decode_file
from redline.rules import RULES, FileType, Severity

router = APIRouter()
SessionFactory = Annotated[sessionmaker[Session], Depends(session_factory)]
SignedIn = Annotated[User, Depends(current_user)]
# The ID columns are 32-bit integers: larger values would overflow in SQL (a 500), not miss.
RepoId = Annotated[int, Path(ge=1, le=2**31 - 1)]
ReviewId = Annotated[int, Path(ge=1, le=2**31 - 1)]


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
    model_config = ConfigDict(strict=True)  # "yes" or 1 is not a boolean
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
def read_settings(repo_id: RepoId, user: SignedIn, factory: SessionFactory) -> SettingsBody:
    with session_scope(factory) as session:
        repo, _ = _own(session, user, repo_id)
        return SettingsBody(enabled=repo.enabled, settings=repo.settings)


@router.put("/repos/{repo_id}/settings")
def update_settings(
    repo_id: RepoId, body: SettingsBody, user: SignedIn, factory: SessionFactory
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
    summary: str | None  # the posted summary (Markdown); None for older or unposted reviews
    findings: list[FindingOut]


class FindingContext(BaseModel):
    finding_id: int
    start_line: int  # number of the first line in `lines`
    lines: list[str]  # secrets masked


CONTEXT_LINES = 3  # shown above and below the finding's line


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


Limit = Annotated[int, Query(ge=1, le=100)]
ReviewStatus = Literal["pending", "posted", "failed"]


def _page(session: Session, query: Select[Review], limit: int, cursor: str | None) -> ReviewPage:
    """Newest first. The cursor is the last row's (created_at, id), so rows added meanwhile
    never shift a page: nothing is repeated or skipped."""
    if cursor is not None:
        query = query.where(tuple_(Review.created_at, Review.id) < _position(cursor))
    rows = list(
        session.scalars(query.order_by(Review.created_at.desc(), Review.id.desc()).limit(limit + 1))
    )
    page = rows[:limit]
    return ReviewPage(
        items=[ReviewOut(**_out(r)) for r in page],
        next_cursor=_cursor(page[-1]) if len(rows) > limit else None,
    )


@router.get("/repos/{repo_id}/reviews")
def list_reviews(
    repo_id: RepoId,
    user: SignedIn,
    factory: SessionFactory,
    limit: Limit = 20,
    cursor: str | None = None,
    pr: Annotated[int | None, Query(ge=1)] = None,
    status: ReviewStatus | None = None,
) -> ReviewPage:
    with session_scope(factory) as session:
        _own(session, user, repo_id)
        query = select(Review).where(Review.repository_id == repo_id)
        if pr is not None:
            query = query.where(Review.pr_number == pr)
        if status is not None:
            query = query.where(Review.status == status)
        return _page(session, query, limit, cursor)


@router.get("/reviews")
def list_all_reviews(
    user: SignedIn,
    factory: SessionFactory,
    limit: Limit = 20,
    cursor: str | None = None,
    repo_id: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
    status: ReviewStatus | None = None,
    severity: Severity | None = None,
) -> ReviewPage:
    """Reviews in every repository the user can see (P5-06), with the same cursor. All filters
    combine; `severity` keeps reviews with at least one finding of exactly that severity. A
    repository the user cannot see gives an empty page, like one without reviews."""
    mine = select(UserRepository.repository_id).where(UserRepository.user_id == user.id)
    query = select(Review).where(Review.repository_id.in_(mine))
    if repo_id is not None:
        query = query.where(Review.repository_id == repo_id)
    if status is not None:
        query = query.where(Review.status == status)
    if severity is not None:
        found = select(Finding.id).where(
            Finding.review_id == Review.id, Finding.severity == severity
        )
        query = query.where(found.exists())
    with session_scope(factory) as session:
        return _page(session, query, limit, cursor)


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
def review_detail(review_id: ReviewId, user: SignedIn, factory: SessionFactory) -> ReviewDetail:
    with session_scope(factory) as session:
        review, repo, _ = _own_review(session, user, review_id)
        findings = session.scalars(
            select(Finding).where(Finding.review_id == review.id).order_by(Finding.id)
        )  # stored most severe first
        return ReviewDetail(
            **_out(review),
            full_name=repo.full_name,
            summary=review.summary,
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


@router.get("/reviews/{review_id}/context")
def review_context(
    review_id: ReviewId, user: SignedIn, factory: SessionFactory
) -> list[FindingContext]:
    """Code around each finding, read from GitHub at the reviewed commit and never stored.
    Findings without a line, or whose file is gone or too large, have no entry."""
    with session_scope(factory) as session:
        review, repo, _ = _own_review(session, user, review_id)
        installation = session.get_one(Installation, repo.installation_id)
        found = [
            (f.id, f.file, f.line)
            for f in session.scalars(
                select(Finding).where(Finding.review_id == review.id).order_by(Finding.id)
            )
            if f.line
        ]
        ref, name, github_id = review.head_sha, repo.full_name, installation.github_installation_id
    if not found:
        return []
    app = worker.github()
    files: dict[str, list[str] | None] = {}
    contexts: list[FindingContext] = []
    try:
        token = app.installation_token(github_id)
        # shortcut: one GitHub request per file with findings, on every view; cache by
        # (repo, sha, path) if reviews with many files make the page slow.
        for finding_id, path, line in found:
            if path not in files:
                files[path] = _file_lines(app, token, name, path, ref)
            lines = files[path]
            if lines is None or line > len(lines):
                continue
            start = max(1, line - CONTEXT_LINES)
            shown = lines[start - 1 : line + CONTEXT_LINES]
            contexts.append(
                FindingContext(
                    finding_id=finding_id,
                    start_line=start,
                    lines=[mask_secrets(text) for text in shown],
                )
            )
    except httpx.HTTPError as exc:
        # Not 502-504: the dashboard retries those as Render waking up, for up to a minute.
        raise HTTPException(424, "could not read the code from GitHub") from exc
    return contexts


def _file_lines(
    app: GitHubApp, token: str, repo_full_name: str, path: str, ref: str
) -> list[str] | None:
    try:
        data = app.get(
            f"/repos/{repo_full_name}/contents/{quote(path, safe='/')}", token, params={"ref": ref}
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:  # file or commit gone (deleted, force-pushed)
            return None
        raise
    text = decode_file(data)
    return None if text is None else text.splitlines()


@router.post("/reviews/{review_id}/rerun", status_code=202)
def rerun(review_id: ReviewId, user: SignedIn, factory: SessionFactory) -> ReviewOut:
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


class UsageDay(BaseModel):
    day: date
    reviews: int
    findings_by_severity: dict[str, int]
    findings_by_rule: dict[str, int]


class Usage(BaseModel):
    start: date  # both inclusive, UTC days
    end: date
    days: list[UsageDay]  # every day in the range, oldest first, zeros included
    reviews: int
    findings_by_severity: dict[str, int]
    findings_by_rule: dict[str, int]


@router.get("/usage")
def usage(
    user: SignedIn,
    factory: SessionFactory,
    window: Annotated[Literal["7d", "30d"], Query(alias="range")] = "7d",
) -> Usage:
    """Posted reviews and their findings per UTC day, over the user's own repositories only.
    Counted from reviews and findings rather than usage_daily, whose per-installation totals
    would include repositories the user cannot see (P4-04)."""
    end = datetime.now(UTC).date()
    start = end - timedelta(days=int(window[:-1]) - 1)
    since = datetime.combine(start, datetime.min.time(), UTC)
    mine = select(UserRepository.repository_id).where(UserRepository.user_id == user.id)
    posted = (Review.status == "posted", Review.created_at >= since, Review.repository_id.in_(mine))
    with session_scope(factory) as session:
        # shortcut: groups rows in Python (portable across SQLite and Postgres); fine for 30
        # days of a private app's reviews, move to GROUP BY if the counts get large.
        review_times = list(session.scalars(select(Review.created_at).where(*posted)))
        finding_rows = list(
            session.execute(
                select(Review.created_at, Finding.severity, Finding.rule_id)
                .join(Finding, Finding.review_id == Review.id)
                .where(*posted)
            )
        )
    reviews = Counter(t.date() for t in review_times)
    severity: dict[date, Counter[str]] = {}
    rule: dict[date, Counter[str]] = {}
    for created, finding_severity, rule_id in finding_rows:
        severity.setdefault(created.date(), Counter())[finding_severity] += 1
        rule.setdefault(created.date(), Counter())[rule_id] += 1
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    return Usage(
        start=start,
        end=end,
        days=[
            UsageDay(
                day=d,
                reviews=reviews[d],
                findings_by_severity=dict(severity.get(d, {})),
                findings_by_rule=dict(rule.get(d, {})),
            )
            for d in days
        ],
        reviews=sum(reviews.values()),
        findings_by_severity=dict(sum(severity.values(), Counter())),
        findings_by_rule=dict(sum(rule.values(), Counter())),
    )


class RuleOut(BaseModel):
    id: str
    title: str
    severity: Severity
    file_type: FileType
    on_by_default: bool


@router.get("/rules")
def list_rules(user: SignedIn) -> list[RuleOut]:
    """The rule catalog (ADR-003), in catalog order, for the dashboard's settings form."""
    return [
        RuleOut(
            id=rule_id,
            title=r.title,
            severity=r.severity,
            file_type=r.file_type,
            on_by_default=r.on_by_default,
        )
        for rule_id, r in RULES.items()
    ]
