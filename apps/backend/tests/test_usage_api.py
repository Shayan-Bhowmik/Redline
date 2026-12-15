"""P4-06: daily usage over a range, summed by hand on seeded data. Runs on SQLite, and on
Postgres with TEST_POSTGRES_URL."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker
from test_api import make_user, repo, repo_id
from test_auth import bearer, client, env  # noqa: F401  (env: autouse fixture)

from redline.db import session_scope
from redline.models import Finding, Review

TODAY = datetime.now(UTC).date()


def at(days_ago: int, clock: time = time(12)) -> datetime:
    return datetime.combine(TODAY - timedelta(days=days_ago), clock, UTC)


def seed(
    factory: sessionmaker[Session],
    repository_id: int,
    created: datetime,
    findings: list[tuple[str, str]],
    status: str = "posted",
) -> None:
    """One review with findings given as (severity, rule)."""
    with session_scope(factory) as session:
        review = Review(
            repository_id=repository_id,
            pr_number=1,
            head_sha=uuid4().hex,
            status=status,
            counts={},
            created_at=created,
        )
        session.add(review)
        session.flush()
        session.add_all(
            Finding(
                review_id=review.id,
                file="f",
                line=1,
                rule_id=rule,
                severity=severity,
                message="m",
                suggestion=None,
            )
            for severity, rule in findings
        )


def usage(token: str, **params: str) -> dict[str, Any]:
    response = client().get("/usage", params=params, headers=bearer(token))
    assert response.status_code == 200, response.text
    return dict(response.json())


@pytest.fixture
def seeded(migrated_factory: sessionmaker[Session]) -> str:
    """The signed-in user's token; their repositories and someone else's, with reviews."""
    token = make_user(
        migrated_factory, 1, [repo(3001, "me/admin", True), repo(3002, "me/read", False)]
    )
    other = make_user(migrated_factory, 2, [repo(3003, "them/app", True)], 2002)
    mine, read, theirs = (
        repo_id(token, "me/admin"),
        repo_id(token, "me/read"),
        repo_id(other, "them/app"),
    )
    f = migrated_factory
    seed(f, mine, at(0), [("high", "TF001"), ("high", "TF001"), ("low", "DF002")])
    seed(f, read, at(0, time(0)), [("medium", "GHA003")])  # first second of today
    seed(f, mine, at(2), [])  # a review with no findings
    seed(f, mine, at(6, time(0)), [("critical", "SEC001")])  # first second of the 7-day range
    seed(f, mine, at(7, time(23, 59, 59)), [("high", "TF001")])  # last second before it
    seed(f, mine, at(20), [("low", "DF002")])
    seed(f, mine, at(31), [("high", "TF001")])  # outside 30 days too
    seed(f, mine, at(0), [("high", "TF001")], status="pending")  # not posted: not counted
    seed(f, mine, at(1), [("high", "TF001")], status="failed")
    seed(f, theirs, at(0), [("critical", "SEC001")] * 5)  # another tenant: never counted
    return token


def test_seven_days_sums(seeded: str) -> None:
    body = usage(seeded)  # 7d is the default
    assert (body["start"], body["end"]) == (
        (TODAY - timedelta(days=6)).isoformat(),
        TODAY.isoformat(),
    )
    assert body["reviews"] == 4
    assert body["findings_by_severity"] == {"high": 2, "low": 1, "medium": 1, "critical": 1}
    assert body["findings_by_rule"] == {"TF001": 2, "DF002": 1, "GHA003": 1, "SEC001": 1}
    days = {d["day"]: d for d in body["days"]}
    assert list(days) == [(TODAY - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]
    today = days[TODAY.isoformat()]
    assert (today["reviews"], today["findings_by_severity"], today["findings_by_rule"]) == (
        2,
        {"high": 2, "low": 1, "medium": 1},
        {"TF001": 2, "DF002": 1, "GHA003": 1},
    )
    assert days[(TODAY - timedelta(days=2)).isoformat()]["reviews"] == 1
    assert days[(TODAY - timedelta(days=6)).isoformat()]["findings_by_rule"] == {"SEC001": 1}
    empty = days[(TODAY - timedelta(days=1)).isoformat()]  # only a failed review that day
    assert (empty["reviews"], empty["findings_by_severity"], empty["findings_by_rule"]) == (
        0,
        {},
        {},
    )
    # The daily rows add up to the totals.
    assert sum(d["reviews"] for d in body["days"]) == body["reviews"]


def test_thirty_days_sums(seeded: str) -> None:
    body = usage(seeded, range="30d")
    assert len(body["days"]) == 30
    assert body["reviews"] == 6
    assert body["findings_by_severity"] == {"high": 3, "low": 2, "medium": 1, "critical": 1}
    assert body["findings_by_rule"] == {"TF001": 3, "DF002": 2, "GHA003": 1, "SEC001": 1}
    assert date.fromisoformat(body["start"]) == TODAY - timedelta(days=29)


def test_no_repositories_means_zeros(migrated_factory: sessionmaker[Session]) -> None:
    token = make_user(migrated_factory, 9, [])
    body = usage(token)
    assert (body["reviews"], body["findings_by_severity"], len(body["days"])) == (0, {}, 7)


def test_bad_range_and_no_sign_in(seeded: str) -> None:
    assert (
        client().get("/usage", params={"range": "90d"}, headers=bearer(seeded)).status_code == 422
    )
    assert client().get("/usage").status_code == 401
