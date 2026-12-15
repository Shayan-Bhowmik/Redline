"""The PRD's access patterns (section 8.4 tables, 8.5 routes, FR-14, FR-25, FR-33) as queries on
the migrated schema. Runs on SQLite, and on Postgres when TEST_POSTGRES_URL is set."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_scope
from redline.models import (
    Finding,
    Installation,
    Repository,
    Review,
    UsageDaily,
    User,
    UserInstallation,
)

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def seed(session: Session, n: int) -> tuple[User, Installation, Repository]:
    """User n, who may see installation n, which has repository n."""
    user = User(github_id=1000 + n, login=f"user{n}", created_at=NOW)
    installation = Installation(
        github_installation_id=2000 + n, account_login=f"org{n}", created_at=NOW
    )
    session.add_all([user, installation])
    session.flush()
    session.add(UserInstallation(user_id=user.id, installation_id=installation.id))
    repo = Repository(
        github_repo_id=3000 + n, installation_id=installation.id, full_name=f"org{n}/repo"
    )
    session.add(repo)
    session.flush()
    return user, installation, repo


def review(
    repo: Repository, pr: int = 1, sha: str = "a" * 40, *, run: int = 1, at: datetime = NOW
) -> Review:
    return Review(repository_id=repo.id, pr_number=pr, head_sha=sha, run=run, created_at=at)


def finding(review_id: int, rule: str = "TF001", severity: str = "critical") -> Finding:
    return Finding(
        review_id=review_id,
        file="main.tf",
        line=3,
        rule_id=rule,
        severity=severity,
        message="redacted text",
    )


def count(session: Session, model: type) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_defaults_on_insert(migrated_factory: sessionmaker[Session]) -> None:
    with session_scope(migrated_factory) as session:
        _, installation, repo = seed(session, 1)
        r = review(repo)
        session.add(r)
        session.flush()
        assert (installation.status, repo.enabled, repo.settings) == ("active", True, {})
        assert (r.run, r.status, r.counts, r.github_review_id) == (1, "pending", {}, None)


@pytest.mark.parametrize(
    "duplicate",
    [
        lambda: User(github_id=1001, login="again", created_at=NOW),
        lambda: Installation(github_installation_id=2001, account_login="x", created_at=NOW),
        lambda: Repository(github_repo_id=3001, installation_id=1, full_name="x/y"),
    ],
    ids=["user", "installation", "repository"],
)
def test_github_ids_are_unique(migrated_factory: sessionmaker[Session], duplicate: object) -> None:
    """Login, installation events and webhooks upsert by GitHub ID, so one row per ID."""
    with session_scope(migrated_factory) as session:
        seed(session, 1)
    with pytest.raises(IntegrityError), session_scope(migrated_factory) as session:
        session.add(duplicate())  # type: ignore[operator]


def test_lookup_by_github_ids(migrated_factory: sessionmaker[Session]) -> None:
    """A webhook names the installation and repository by their GitHub IDs."""
    with session_scope(migrated_factory) as session:
        seed(session, 1)
        seed(session, 2)
    with session_scope(migrated_factory) as session:
        repo = session.scalars(select(Repository).where(Repository.github_repo_id == 3002)).one()
        installation = session.scalars(
            select(Installation).where(Installation.github_installation_id == 2002)
        ).one()
        assert repo.installation_id == installation.id
        assert repo.full_name == "org2/repo"


def test_user_sees_only_their_installations_repos_and_reviews(
    migrated_factory: sessionmaker[Session],
) -> None:
    """FR-25: every dashboard read is joined through user_installations."""
    with session_scope(migrated_factory) as session:
        alice, _, repo_a = seed(session, 1)
        bob, _, repo_b = seed(session, 2)
        theirs = review(repo_b)
        session.add_all([review(repo_a), theirs])
        session.flush()
        alice_id, bob_id, theirs_id = alice.id, bob.id, theirs.id

    def visible_repos(user_id: int) -> list[str]:
        with session_scope(migrated_factory) as session:
            return list(
                session.scalars(
                    select(Repository.full_name)
                    .join(
                        UserInstallation,
                        UserInstallation.installation_id == Repository.installation_id,
                    )
                    .where(UserInstallation.user_id == user_id)
                )
            )

    def review_for(user_id: int, review_id: int) -> Review | None:
        with session_scope(migrated_factory) as session:
            return session.scalars(
                select(Review)
                .join(Repository, Repository.id == Review.repository_id)
                .join(
                    UserInstallation, UserInstallation.installation_id == Repository.installation_id
                )
                .where(Review.id == review_id, UserInstallation.user_id == user_id)
            ).one_or_none()

    assert visible_repos(alice_id) == ["org1/repo"]
    assert visible_repos(bob_id) == ["org2/repo"]
    assert review_for(bob_id, theirs_id) is not None
    assert review_for(alice_id, theirs_id) is None  # the API answers 404


def test_repository_settings_round_trip(migrated_factory: sessionmaker[Session]) -> None:
    """GET|PUT /repos/{id}/settings and FR-20's on/off switch."""
    settings = {"preset": "strict", "rules": {"TF005": False}, "ignore": ["docs/**"]}
    with session_scope(migrated_factory) as session:
        _, _, repo = seed(session, 1)
        repo_id = repo.id
    with session_scope(migrated_factory) as session:
        repo = session.get_one(Repository, repo_id)
        repo.settings = settings
        repo.enabled = False
    with session_scope(migrated_factory) as session:
        repo = session.get_one(Repository, repo_id)
        assert (repo.settings, repo.enabled) == (settings, False)


def test_one_review_per_commit_and_reruns_add_runs(
    migrated_factory: sessionmaker[Session],
) -> None:
    """FR-14 holds for webhook reviews (run 1); a rerun is a new row with the next run."""
    with session_scope(migrated_factory) as session:
        _, _, repo = seed(session, 1)
        session.add_all([review(repo), review(repo, sha="b" * 40), review(repo, pr=2)])
    with pytest.raises(IntegrityError), session_scope(migrated_factory) as session:
        session.add(review(repo))
    with session_scope(migrated_factory) as session:
        session.add(review(repo, run=2))
    with session_scope(migrated_factory) as session:
        latest = session.scalar(
            select(func.max(Review.run)).where(
                Review.repository_id == repo.id, Review.pr_number == 1, Review.head_sha == "a" * 40
            )
        )
        assert latest == 2


def test_review_history_cursor_pagination_is_stable(
    migrated_factory: sessionmaker[Session],
) -> None:
    """GET /repos/{id}/reviews: newest first, filtered by PR, keyed on (created_at, id), so
    rows with the same time are neither skipped nor repeated."""
    with session_scope(migrated_factory) as session:
        _, _, repo = seed(session, 1)
        _, _, other = seed(session, 2)
        times = [NOW - timedelta(minutes=m) for m in (0, 0, 0, 5, 5, 9, 12)]
        session.add_all(review(repo, sha=f"{i:040d}", at=t) for i, t in enumerate(times))
        session.add_all([review(repo, pr=2), review(other)])  # filtered out below
        repo_id = repo.id

    def page(cursor: tuple[datetime, int] | None) -> list[Review]:
        query = (
            select(Review)
            .where(Review.repository_id == repo_id, Review.pr_number == 1)
            .order_by(Review.created_at.desc(), Review.id.desc())
            .limit(3)
        )
        if cursor:
            query = query.where(tuple_(Review.created_at, Review.id) < cursor)
        with session_scope(migrated_factory) as session:
            return list(session.scalars(query))

    seen: list[int] = []
    cursor = None
    while rows := page(cursor):
        seen += [r.id for r in rows]
        cursor = (rows[-1].created_at, rows[-1].id)
    assert len(seen) == len(set(seen)) == 7
    with session_scope(migrated_factory) as session:
        ordered = session.scalars(
            select(Review.id)
            .where(Review.repository_id == repo_id, Review.pr_number == 1)
            .order_by(Review.created_at.desc(), Review.id.desc())
        )
        assert seen == list(ordered)


def test_review_detail_findings_and_resolution(migrated_factory: sessionmaker[Session]) -> None:
    """GET /reviews/{id} lists its findings; FR-16 marks a finding fixed by a later review."""
    with session_scope(migrated_factory) as session:
        _, _, repo = seed(session, 1)
        first, second = review(repo), review(repo, sha="b" * 40)
        session.add_all([first, second])
        session.flush()
        fixed, kept = finding(first.id), finding(first.id, "DKR002", "low")
        session.add_all([fixed, kept, finding(second.id, "DKR002", "low")])
        session.flush()
        fixed.resolved_in_review_id = second.id
        first_id, second_id = first.id, second.id
    with session_scope(migrated_factory) as session:
        rows = session.scalars(
            select(Finding).where(Finding.review_id == first_id).order_by(Finding.id)
        ).all()
        assert [(f.rule_id, f.resolved_in_review_id) for f in rows] == [
            ("TF001", second_id),
            ("DKR002", None),
        ]


def test_finding_severity_must_be_known(migrated_factory: sessionmaker[Session]) -> None:
    with session_scope(migrated_factory) as session:
        _, _, repo = seed(session, 1)
        r = review(repo)
        session.add(r)
        session.flush()
        review_id = r.id
    with pytest.raises(IntegrityError), session_scope(migrated_factory) as session:
        session.add(finding(review_id, severity="urgent"))


def test_usage_daily_one_row_per_day_and_range_sum(
    migrated_factory: sessionmaker[Session],
) -> None:
    """GET /usage?range=7d: daily counters per installation, summed over a date range."""
    today = date(2026, 12, 15)
    with session_scope(migrated_factory) as session:
        _, mine, _ = seed(session, 1)
        _, other, _ = seed(session, 2)
        for days_ago, reviews in ((0, 2), (3, 4), (6, 1), (7, 50)):
            session.add(
                UsageDaily(
                    installation_id=mine.id,
                    day=today - timedelta(days_ago),
                    review_count=reviews,
                    findings_by_severity={"high": reviews},
                )
            )
        session.add(UsageDaily(installation_id=other.id, day=today, review_count=99))
        mine_id = mine.id
    with pytest.raises(IntegrityError), session_scope(migrated_factory) as session:
        session.add(UsageDaily(installation_id=mine_id, day=today))
    with session_scope(migrated_factory) as session:
        rows = session.scalars(
            select(UsageDaily)
            .where(
                UsageDaily.installation_id == mine_id, UsageDaily.day > today - timedelta(days=7)
            )
            .order_by(UsageDaily.day)
        ).all()
        assert [r.review_count for r in rows] == [1, 4, 2]
        assert sum(r.findings_by_severity["high"] for r in rows) == 7


def test_retention_cleanup_deletes_old_reviews_with_their_findings(
    migrated_factory: sessionmaker[Session],
) -> None:
    """FR-33: one DELETE by age; findings go with their review, and a kept finding that a
    deleted review had resolved stays, unresolved."""
    with session_scope(migrated_factory) as session:
        _, _, repo = seed(session, 1)
        old, recent = review(repo, at=NOW - timedelta(days=91)), review(repo, sha="b" * 40)
        session.add_all([old, recent])
        session.flush()
        session.add(finding(old.id))
        kept = finding(recent.id)
        session.add(kept)
        session.flush()
        kept.resolved_in_review_id = old.id  # unusual, but the link must not block deletion
        recent_id = recent.id
    with session_scope(migrated_factory) as session:
        deleted = session.execute(
            delete(Review).where(Review.created_at < NOW - timedelta(days=90))
        )
        assert deleted.rowcount == 1  # type: ignore[attr-defined]
    with session_scope(migrated_factory) as session:
        assert session.scalars(select(Review.id)).all() == [recent_id]
        rows = session.scalars(select(Finding)).all()
        assert [(f.review_id, f.resolved_in_review_id) for f in rows] == [(recent_id, None)]


def test_removing_an_installation_removes_its_data(
    migrated_factory: sessionmaker[Session],
) -> None:
    """When an installation row is deleted, nothing of its tenant data is left behind."""
    with session_scope(migrated_factory) as session:
        _, installation, repo = seed(session, 1)
        seed(session, 2)
        r = review(repo)
        session.add(r)
        session.flush()
        session.add_all(
            [finding(r.id), UsageDaily(installation_id=installation.id, day=NOW.date())]
        )
        installation_id = installation.id
    with session_scope(migrated_factory) as session:
        session.execute(delete(Installation).where(Installation.id == installation_id))
    with session_scope(migrated_factory) as session:
        remaining = [
            count(session, m)
            for m in (UserInstallation, Repository, Review, Finding, UsageDaily, User)
        ]
        assert remaining == [1, 1, 0, 0, 0, 2]  # users stay; they may belong to other tenants
