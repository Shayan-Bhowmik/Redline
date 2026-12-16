"""P4-05: review history with cursor pagination and filters, review detail, and rerun.
Runs on SQLite, and on Postgres with TEST_POSTGRES_URL."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from conftest import BOT_SLUG, PullRequestState
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_api import make_user, repo, repo_id
from test_auth import bearer, client, env  # noqa: F401  (env: autouse fixture)
from test_comments import JOB, REPO, REVIEWS, contents_response, mock_pull_request

from redline import worker
from redline.db import session_scope
from redline.github_app import API_URL, GitHubApp
from redline.models import Finding, Job, Review

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def add_reviews(
    factory: sessionmaker[Session], repository_id: int, specs: list[dict[str, Any]]
) -> None:
    with session_scope(factory) as session:
        for n, spec in enumerate(specs):
            fields = {"pr_number": 1, "head_sha": f"sha{n}", "status": "posted", "counts": {}}
            session.add(Review(repository_id=repository_id, **(fields | spec)))


def page(token: str, rid: int, **params: Any) -> dict[str, Any]:
    response = client().get(f"/repos/{rid}/reviews", params=params, headers=bearer(token))
    assert response.status_code == 200, response.text
    return dict(response.json())


@pytest.fixture
def owner(migrated_factory: sessionmaker[Session]) -> tuple[str, int]:
    token = make_user(migrated_factory, 1, [repo(3001, "org/app", admin=True)])
    return token, repo_id(token, "org/app")


def test_pagination_is_stable_with_equal_times_and_new_rows(
    migrated_factory: sessionmaker[Session], owner: tuple[str, int]
) -> None:
    token, rid = owner
    # 3 reviews share every timestamp, so the ID has to break ties.
    add_reviews(
        migrated_factory, rid, [{"created_at": T0 + timedelta(hours=n // 3)} for n in range(25)]
    )
    expected = [
        r.id
        for r in sorted(_all(migrated_factory), key=lambda r: (r.created_at, r.id), reverse=True)
    ]

    seen: list[int] = []
    first = page(token, rid, limit=7)
    seen += [r["id"] for r in first["items"]]
    # A review stored while the user pages (the newest) must not shift the next pages.
    add_reviews(migrated_factory, rid, [{"created_at": T0 + timedelta(days=30), "head_sha": "new"}])
    cursor = first["next_cursor"]
    while cursor:
        body = page(token, rid, limit=7, cursor=cursor)
        seen += [r["id"] for r in body["items"]]
        cursor = body["next_cursor"]
    assert seen == expected  # each review exactly once, newest first
    assert len(first["items"]) == 7


def _all(factory: sessionmaker[Session]) -> list[Review]:
    with session_scope(factory) as session:
        return list(session.scalars(select(Review)))


def test_last_page_has_no_cursor(
    migrated_factory: sessionmaker[Session], owner: tuple[str, int]
) -> None:
    token, rid = owner
    add_reviews(
        migrated_factory, rid, [{"created_at": T0 + timedelta(minutes=n)} for n in range(4)]
    )
    assert page(token, rid, limit=4)["next_cursor"] is None
    assert page(token, rid)["next_cursor"] is None
    assert page(token, rid, limit=3)["next_cursor"] is not None


def test_filters_by_pull_request_and_status(
    migrated_factory: sessionmaker[Session], owner: tuple[str, int]
) -> None:
    token, rid = owner
    add_reviews(
        migrated_factory,
        rid,
        [
            {"pr_number": 1, "status": "posted", "created_at": T0},
            {"pr_number": 2, "status": "posted", "created_at": T0},
            {"pr_number": 2, "status": "failed", "created_at": T0},
        ],
    )
    assert [r["pr_number"] for r in page(token, rid, pr=2)["items"]] == [2, 2]
    assert [r["status"] for r in page(token, rid, pr=2, status="failed")["items"]] == ["failed"]
    assert page(token, rid, status="pending")["items"] == []


@pytest.mark.parametrize(
    "params",
    [
        {"cursor": "not-a-cursor"},
        {"cursor": "fA=="},
        {"limit": 0},
        {"limit": 101},
        {"status": "done"},
        {"pr": 0},
    ],
)
def test_bad_query_rejected(owner: tuple[str, int], params: dict[str, Any]) -> None:
    token, rid = owner
    response = client().get(f"/repos/{rid}/reviews", params=params, headers=bearer(token))
    assert response.status_code in (400, 422)


def test_detail_has_findings(
    migrated_factory: sessionmaker[Session], owner: tuple[str, int]
) -> None:
    token, rid = owner
    add_reviews(migrated_factory, rid, [{"created_at": T0, "counts": {"high": 1}}])
    review_id = _all(migrated_factory)[0].id
    with session_scope(migrated_factory) as session:
        session.add(
            Finding(
                review_id=review_id,
                file="main.tf",
                line=3,
                rule_id="TF001",
                severity="high",
                message="open to the world",
                suggestion=None,
            )
        )
    body = client().get(f"/reviews/{review_id}", headers=bearer(token)).json()
    assert body["full_name"] == "org/app"
    assert body["counts"] == {"high": 1}
    assert [(f["file"], f["line"], f["rule_id"]) for f in body["findings"]] == [
        ("main.tf", 3, "TF001")
    ]
    assert body["summary"] is None  # stored before summaries were kept


def test_detail_has_the_posted_summary(
    migrated_factory: sessionmaker[Session], owner: tuple[str, int]
) -> None:
    token, rid = owner
    add_reviews(migrated_factory, rid, [{"created_at": T0, "summary": "## Redline review"}])
    review_id = _all(migrated_factory)[0].id
    body = client().get(f"/reviews/{review_id}", headers=bearer(token)).json()
    assert body["summary"] == "## Redline review"


MAIN_TF = "\n".join(f"line {n}" for n in range(1, 11)) + "\n"


@pytest.fixture
def with_findings(
    migrated_factory: sessionmaker[Session],
    github: tuple[GitHubApp, respx.MockRouter],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[str, int, respx.MockRouter]:
    """A review of org/app at sha0 with findings in main.tf (lines 2 and 9), gone.tf and no line.
    Installation 42, the one the mocked GitHub issues tokens for."""
    token = make_user(migrated_factory, 1, [repo(3001, "org/app", admin=True)], 42)
    rid = repo_id(token, "org/app")
    app, router = github
    monkeypatch.setattr(worker, "github", lambda: app)
    add_reviews(migrated_factory, rid, [{"created_at": T0}])
    review_id = _all(migrated_factory)[0].id
    with session_scope(migrated_factory) as session:
        for file, line in [("main.tf", 2), ("main.tf", 9), ("gone.tf", 1), ("main.tf", None)]:
            session.add(
                Finding(
                    review_id=review_id,
                    file=file,
                    line=line,
                    rule_id="TF001",
                    severity="high",
                    message="m",
                    suggestion=None,
                )
            )
    return token, review_id, router


def context(token: str, review_id: int) -> Any:
    return client().get(f"/reviews/{review_id}/context", headers=bearer(token))


def test_context_has_lines_around_each_finding(
    with_findings: tuple[str, int, respx.MockRouter],
) -> None:
    token, review_id, router = with_findings
    main = router.get(f"{API_URL}/repos/org/app/contents/main.tf", params={"ref": "sha0"}).mock(
        return_value=httpx.Response(200, json=contents_response(MAIN_TF))
    )
    router.get(f"{API_URL}/repos/org/app/contents/gone.tf").mock(
        return_value=httpx.Response(404, json={})
    )
    response = context(token, review_id)
    assert response.status_code == 200, response.text
    found = [(c["start_line"], c["lines"]) for c in response.json()]
    assert found == [
        (1, ["line 1", "line 2", "line 3", "line 4", "line 5"]),  # clipped at the top
        (6, ["line 6", "line 7", "line 8", "line 9", "line 10"]),  # and at the end
    ]  # gone.tf (404) and the finding without a line have none
    assert main.call_count == 1  # each file read once


def test_context_masks_secrets(with_findings: tuple[str, int, respx.MockRouter]) -> None:
    token, review_id, router = with_findings
    key = "AKIA" + "Q7RZ3MX8KW2PL5NB"  # split so the repository's own scan stays quiet
    text = MAIN_TF.replace("line 3", f'key = "{key}"')
    router.get(f"{API_URL}/repos/org/app/contents/main.tf").mock(
        return_value=httpx.Response(200, json=contents_response(text))
    )
    router.get(f"{API_URL}/repos/org/app/contents/gone.tf").mock(
        return_value=httpx.Response(404, json={})
    )
    body = context(token, review_id).text
    assert key not in body and "AKIA… (20 characters)" in body


def test_context_github_failure_is_424_not_a_retry_status(
    with_findings: tuple[str, int, respx.MockRouter],
) -> None:
    token, review_id, router = with_findings
    router.get(f"{API_URL}/repos/org/app/contents/main.tf").mock(
        return_value=httpx.Response(500, json={})
    )
    response = context(token, review_id)
    assert response.status_code == 424
    assert response.json()["detail"] == "could not read the code from GitHub"


def test_other_tenants_reviews_are_not_found(migrated_factory: sessionmaker[Session]) -> None:
    """FR-25: listing, detail and rerun all answer 404 for someone else's repository."""
    alice = make_user(migrated_factory, 1, [repo(3001, "alice/app", admin=True)], 2001)
    bob = make_user(migrated_factory, 2, [repo(3002, "bob/app", admin=True)], 2002)
    bobs = repo_id(bob, "bob/app")
    add_reviews(migrated_factory, bobs, [{"created_at": T0}])
    review_id = _all(migrated_factory)[0].id
    c = client()
    assert c.get(f"/repos/{bobs}/reviews", headers=bearer(alice)).status_code == 404
    assert c.get(f"/reviews/{review_id}", headers=bearer(alice)).status_code == 404
    assert c.get(f"/reviews/{review_id}/context", headers=bearer(alice)).status_code == 404
    assert c.post(f"/reviews/{review_id}/rerun", headers=bearer(alice)).status_code == 404
    assert c.get(f"/reviews/{review_id}", headers=bearer(bob)).status_code == 200


def test_rerun_needs_admin_and_an_enabled_repository(
    migrated_factory: sessionmaker[Session],
) -> None:
    reader = make_user(migrated_factory, 1, [repo(3001, "org/app", admin=False)])
    admin = make_user(migrated_factory, 2, [repo(3001, "org/app", admin=True)])
    rid = repo_id(admin, "org/app")
    add_reviews(migrated_factory, rid, [{"created_at": T0}])
    review_id = _all(migrated_factory)[0].id
    c = client()
    assert c.post(f"/reviews/{review_id}/rerun", headers=bearer(reader)).status_code == 403
    off = {"enabled": False, "settings": {}}
    assert c.put(f"/repos/{rid}/settings", json=off, headers=bearer(admin)).is_success
    assert c.post(f"/reviews/{review_id}/rerun", headers=bearer(admin)).status_code == 409
    assert len(_all(migrated_factory)) == 1  # no record was added


@pytest.mark.parametrize("endpoint", ["/repos/1/reviews", "/reviews/1", "/reviews"])
def test_endpoints_require_sign_in(migrated_factory: sessionmaker[Session], endpoint: str) -> None:
    assert client().get(endpoint).status_code == 401
    assert client().post("/reviews/1/rerun").status_code == 401


def test_rerun_creates_a_new_review_record(
    github: tuple[GitHubApp, respx.MockRouter],
    pr_state: Callable[[int], PullRequestState],
    migrated_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Done-when: a rerun adds a record (the next run of the same commit) that the worker posts
    and completes; the original stays as it was."""
    app, router = github
    state = pr_state(9)
    monkeypatch.setattr(worker, "github", lambda: app)
    mock_pull_request(router)
    router.get(f"{API_URL}/repos/{REPO}/contents/.redline.yml").respond(404, json={})
    posted = router.post(REVIEWS).respond(200, json={"id": 4})
    token = make_user(migrated_factory, 1, [repo(9001, REPO, admin=True)])  # 9001: JOB["repo_id"]
    rid = repo_id(token, REPO)
    worker.review({**JOB, "head_sha": "h1", "base_sha": "base"})
    (original,) = page(token, rid)["items"]
    # GitHub now shows the app's review of h1, which stops a webhook retry, not a rerun.
    state.reviews.append({"id": 4, "user": {"login": f"{BOT_SLUG}[bot]"}, "commit_id": "h1"})
    worker.review({**JOB, "head_sha": "h1", "base_sha": "base"})
    assert posted.call_count == 1

    c = client()
    response = c.post(f"/reviews/{original['id']}/rerun", headers=bearer(token))
    assert response.status_code == 202
    rerun = response.json()
    assert (rerun["run"], rerun["status"], rerun["head_sha"]) == (2, "pending", "h1")
    assert rerun["id"] != original["id"]

    assert worker.run_once(migrated_factory)  # the queued job
    assert posted.call_count == 2  # the same commit was reviewed again on purpose
    done = c.get(f"/reviews/{rerun['id']}", headers=bearer(token)).json()
    assert done["status"] == "posted" and done["findings"] and done["github_review_id"] == 4
    assert c.get(f"/reviews/{original['id']}", headers=bearer(token)).json()["run"] == 1
    assert [r["run"] for r in page(token, rid)["items"]] == [2, 1]

    # A second rerun is run 3; if it cannot be reviewed, its record says so.
    third = c.post(f"/reviews/{original['id']}/rerun", headers=bearer(token)).json()
    assert third["run"] == 3
    with session_scope(migrated_factory) as session:
        job = session.scalars(select(Job).order_by(Job.id.desc())).first()
        assert job is not None and job.payload["review_id"] == third["id"]
    off = {"enabled": False, "settings": {}}
    assert c.put(f"/repos/{rid}/settings", json=off, headers=bearer(token)).is_success
    assert worker.run_once(migrated_factory)
    assert c.get(f"/reviews/{third['id']}", headers=bearer(token)).json()["status"] == "failed"


# --- all repositories (P5-06) -----------------------------------------------------------------


def all_reviews(token: str, **params: Any) -> dict[str, Any]:
    response = client().get("/reviews", params=params, headers=bearer(token))
    assert response.status_code == 200, response.text
    return dict(response.json())


def add_findings(factory: sessionmaker[Session], severities: dict[str, list[str]]) -> None:
    """Findings for reviews by head_sha: sha -> severities."""
    with session_scope(factory) as session:
        for review in session.scalars(select(Review)):
            for n, severity in enumerate(severities.get(review.head_sha, [])):
                session.add(
                    Finding(
                        review_id=review.id,
                        file="main.tf",
                        line=n + 1,
                        rule_id="TF001",
                        severity=severity,
                        message="m",
                        suggestion=None,
                    )
                )


@pytest.fixture
def two_repos(migrated_factory: sessionmaker[Session]) -> tuple[str, int, int]:
    """A user with org/app and org/web, each with reviews; and someone else's review."""
    token = make_user(
        migrated_factory, 1, [repo(3001, "org/app", admin=True), repo(3002, "org/web", False)]
    )
    app, web = repo_id(token, "org/app"), repo_id(token, "org/web")
    other = make_user(migrated_factory, 2, [repo(3009, "eve/secret", admin=True)], 2009)
    add_reviews(
        migrated_factory, repo_id(other, "eve/secret"), [{"head_sha": "eve", "created_at": T0}]
    )
    add_reviews(
        migrated_factory,
        app,
        [
            {"head_sha": "a1", "status": "posted", "created_at": T0 + timedelta(hours=1)},
            {"head_sha": "a2", "status": "failed", "created_at": T0 + timedelta(hours=2)},
            {"head_sha": "a3", "status": "posted", "created_at": T0 + timedelta(hours=3)},
        ],
    )
    add_reviews(
        migrated_factory,
        web,
        [
            {"head_sha": "w1", "status": "posted", "created_at": T0 + timedelta(hours=4)},
            {"head_sha": "w2", "status": "pending", "created_at": T0 + timedelta(hours=5)},
        ],
    )
    add_findings(
        migrated_factory,
        {"a1": ["critical", "low"], "a3": ["high"], "w1": ["critical"], "eve": ["critical"]},
    )
    return token, app, web


def shas(body: dict[str, Any]) -> list[str]:
    return [r["head_sha"] for r in body["items"]]


def test_all_reviews_across_own_repositories_only(two_repos: tuple[str, int, int]) -> None:
    token, _, _ = two_repos
    assert shas(all_reviews(token)) == ["w2", "w1", "a3", "a2", "a1"]  # never eve's


def test_all_reviews_filters_combine(two_repos: tuple[str, int, int]) -> None:
    token, app, web = two_repos
    assert shas(all_reviews(token, repo_id=app)) == ["a3", "a2", "a1"]
    assert shas(all_reviews(token, status="posted")) == ["w1", "a3", "a1"]
    assert shas(all_reviews(token, severity="critical")) == ["w1", "a1"]
    assert shas(all_reviews(token, severity="critical", repo_id=app)) == ["a1"]
    assert shas(all_reviews(token, severity="high", status="posted", repo_id=app)) == ["a3"]
    assert shas(all_reviews(token, severity="low", repo_id=web)) == []
    assert shas(all_reviews(token, severity="critical", status="failed")) == []


def test_all_reviews_page_through_a_filter(two_repos: tuple[str, int, int]) -> None:
    """Paging applies after filtering: full pages, nothing repeated or skipped."""
    token, _, _ = two_repos
    first = all_reviews(token, status="posted", limit=2)
    assert shas(first) == ["w1", "a3"]
    rest = all_reviews(token, status="posted", limit=2, cursor=first["next_cursor"])
    assert shas(rest) == ["a1"] and rest["next_cursor"] is None


def test_all_reviews_of_someone_elses_repository_are_empty(
    migrated_factory: sessionmaker[Session], two_repos: tuple[str, int, int]
) -> None:
    token, _, _ = two_repos
    with session_scope(migrated_factory) as session:
        eves = next(r.repository_id for r in session.scalars(select(Review)) if r.head_sha == "eve")
    assert all_reviews(token, repo_id=eves)["items"] == []


@pytest.mark.parametrize(
    "params",
    [
        {"severity": "urgent"},
        {"status": "done"},
        {"repo_id": 0},
        {"repo_id": 2**31},
        {"limit": 101},
    ],
)
def test_all_reviews_bad_query_rejected(
    two_repos: tuple[str, int, int], params: dict[str, Any]
) -> None:
    token, _, _ = two_repos
    assert client().get("/reviews", params=params, headers=bearer(token)).status_code == 422
