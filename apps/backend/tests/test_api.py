"""P4-04: installations, repositories and settings for the signed-in user, synced from GitHub at
sign-in; changed settings apply to the next review. Runs on SQLite, and on Postgres with
TEST_POSTGRES_URL."""

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
import respx
from conftest import PullRequestState
from sqlalchemy.orm import Session, sessionmaker
from test_auth import KEY, bearer, client, env, sign_in  # noqa: F401  (env: autouse fixture)
from test_comments import JOB, REPO, REVIEWS, mock_pull_request

from redline import auth
from redline.access import sync_access
from redline.db import session_scope
from redline.github_app import API_URL, GitHubApp
from redline.models import User
from redline.rules import RULES

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def installation(github_id: int, login: str, **extra: Any) -> dict[str, Any]:
    return {"id": github_id, "account": {"login": login}, "suspended_at": None} | extra


def repo(github_id: int, full_name: str, admin: bool) -> dict[str, Any]:
    return {"id": github_id, "full_name": full_name, "permissions": {"admin": admin, "pull": True}}


@pytest.fixture
def access() -> dict[int, list[dict[str, Any]]]:
    """What GitHub says the signed-in user can access: installation ID -> repositories."""
    return {2001: [repo(3001, "octo-org/infra", admin=True), repo(3002, "octo-org/web", False)]}


@pytest.fixture
def github_user(access: dict[int, list[dict[str, Any]]]) -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        router.post(auth.EXCHANGE_URL).respond(200, json={"access_token": "ghu_" + "x" * 36})
        router.get(f"{API_URL}/user").respond(200, json={"id": 583231, "login": "octocat"})
        router.get(f"{API_URL}/user/installations").mock(
            side_effect=lambda _: httpx.Response(
                200,
                json={"installations": [installation(i, "octo-org") for i in access]},
            )
        )
        router.get(url__regex=rf"{API_URL}/user/installations/\d+/repositories").mock(
            side_effect=lambda request: httpx.Response(
                200, json={"repositories": access[int(request.url.path.split("/")[3])]}
            )
        )
        yield router


def signed_in_token() -> str:
    c = client()
    code = sign_in(c)
    return str(c.post("/auth/token", json={"code": code}).json()["token"])


def make_user(
    factory: sessionmaker[Session],
    github_id: int,
    repos: list[dict[str, Any]],
    installation_id: int = 2001,
) -> str:
    """A user with the given access, without the browser flow; their token."""
    with session_scope(factory) as session:
        user = User(github_id=github_id, login=f"u{github_id}", created_at=NOW)
        session.add(user)
        session.flush()
        sync_access(session, user.id, [(installation(installation_id, "org"), repos)], NOW)
        user_id = user.id
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "iss": auth.ISSUER,
        "aud": auth.AUDIENCE,
        "iat": now,
        "exp": now + timedelta(hours=1),
    }
    return jwt.encode(claims, KEY, algorithm="HS256")


def repo_id(token: str, full_name: str) -> int:
    repos = client().get("/repos", headers=bearer(token)).json()
    return int(next(r["id"] for r in repos if r["full_name"] == full_name))


def test_sign_in_lists_the_users_installations_and_repos(github_user: respx.MockRouter) -> None:
    token = signed_in_token()
    c = client()
    assert c.get("/installations", headers=bearer(token)).json() == [
        {"id": 1, "account_login": "octo-org", "status": "active"}
    ]
    repos = c.get("/repos", headers=bearer(token)).json()
    assert [(r["full_name"], r["enabled"], r["can_admin"]) for r in repos] == [
        ("octo-org/infra", True, True),
        ("octo-org/web", True, False),
    ]


def test_lost_access_is_removed_at_next_sign_in(
    github_user: respx.MockRouter, access: dict[int, list[dict[str, Any]]]
) -> None:
    signed_in_token()
    access[2001] = access[2001][:1]  # removed from octo-org/web on GitHub
    token = signed_in_token()
    repos = client().get("/repos", headers=bearer(token)).json()
    assert [r["full_name"] for r in repos] == ["octo-org/infra"]


def test_user_sees_and_changes_only_their_own_repositories(
    migrated_factory: sessionmaker[Session],
) -> None:
    """FR-25: another tenant's repository is not found, for reading and for writing."""
    alice = make_user(migrated_factory, 1, [repo(3001, "alice/app", admin=True)], 2001)
    bob = make_user(migrated_factory, 2, [repo(3002, "bob/app", admin=True)], 2002)
    bobs = repo_id(bob, "bob/app")
    c = client()
    assert [r["full_name"] for r in c.get("/repos", headers=bearer(alice)).json()] == ["alice/app"]
    assert [i["account_login"] for i in c.get("/installations", headers=bearer(alice)).json()] == [
        "org"
    ]
    assert c.get(f"/repos/{bobs}/settings", headers=bearer(alice)).status_code == 404
    body = {"enabled": False, "settings": {}}
    assert c.put(f"/repos/{bobs}/settings", json=body, headers=bearer(alice)).status_code == 404
    assert c.get(f"/repos/{bobs}/settings", headers=bearer(bob)).json()["enabled"] is True
    assert c.get("/repos/999999/settings", headers=bearer(alice)).status_code == 404


def test_only_repository_admins_change_settings(migrated_factory: sessionmaker[Session]) -> None:
    reader = make_user(migrated_factory, 1, [repo(3001, "org/app", admin=False)])
    admin = make_user(migrated_factory, 2, [repo(3001, "org/app", admin=True)])
    rid = repo_id(admin, "org/app")
    c = client()
    body = {"enabled": False, "settings": {"preset": "strict"}}
    response = c.put(f"/repos/{rid}/settings", json=body, headers=bearer(reader))
    assert response.status_code == 403
    assert c.get(f"/repos/{rid}/settings", headers=bearer(reader)).json() == {
        "enabled": True,
        "settings": {},
    }
    assert c.put(f"/repos/{rid}/settings", json=body, headers=bearer(admin)).json() == body
    assert c.get(f"/repos/{rid}/settings", headers=bearer(reader)).json() == body


@pytest.mark.parametrize(
    ("settings", "problem"),
    [
        ({"preset": "paranoid"}, "`preset` must be one of"),
        ({"rules": {"TF999": False}}, "unknown rule `TF999`"),
        ({"ignore": "docs/"}, "`ignore` must be a list"),
        ({"colour": "red"}, "unknown setting `colour`"),
        ({"ignore": ["x" * 100] * 700}, "larger than 64 KB"),
    ],
)
def test_invalid_settings_rejected_with_reasons(
    migrated_factory: sessionmaker[Session], settings: dict[str, Any], problem: str
) -> None:
    token = make_user(migrated_factory, 1, [repo(3001, "org/app", admin=True)])
    rid = repo_id(token, "org/app")
    body = {"enabled": True, "settings": settings}
    response = client().put(f"/repos/{rid}/settings", json=body, headers=bearer(token))
    assert response.status_code == 422
    assert any(problem in p for p in response.json()["detail"])
    assert client().get(f"/repos/{rid}/settings", headers=bearer(token)).json()["settings"] == {}


def test_rules_list_the_whole_catalog(migrated_factory: sessionmaker[Session]) -> None:
    """The settings form shows exactly the rules the analyzers check, in catalog order."""
    token = make_user(migrated_factory, 1, [repo(3001, "org/app", admin=False)])
    rules = client().get("/rules", headers=bearer(token)).json()
    assert [r["id"] for r in rules] == list(RULES)
    assert rules[0] == {
        "id": "SEC001",
        "title": "AWS access key",
        "severity": "critical",
        "file_type": "any",
        "on_by_default": True,
    }
    assert next(r for r in rules if r["id"] == "TF006")["on_by_default"] is False
    assert all(r["title"] for r in rules)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/installations"),
        ("get", "/repos"),
        ("get", "/repos/1/settings"),
        ("put", "/repos/1/settings"),
        ("get", "/rules"),
    ],
)
def test_endpoints_require_sign_in(
    migrated_factory: sessionmaker[Session], method: str, path: str
) -> None:
    body = {"json": {"enabled": True, "settings": {}}} if method == "put" else {}
    assert getattr(client(), method)(path, **body).status_code == 401


def test_next_review_respects_changed_settings(
    github: tuple[GitHubApp, respx.MockRouter],
    pr_state: Callable[[int], PullRequestState],
    migrated_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Done-when: a setting changed through the API applies to the next review, and switching
    the repository off stops reviews."""
    from redline import worker

    app, router = github
    pr_state(9)
    monkeypatch.setattr(worker, "github", lambda: app)
    mock_pull_request(router)
    router.get(f"{API_URL}/repos/{REPO}/contents/.redline.yml").respond(404, json={})
    posted = router.post(REVIEWS).respond(200, json={"id": 4})
    token = make_user(migrated_factory, 1, [repo(9001, REPO, admin=True)])  # 9001: JOB["repo_id"]
    rid = repo_id(token, REPO)

    def review(head: str) -> dict[str, Any] | None:
        before = posted.call_count
        worker.review({**JOB, "head_sha": head, "base_sha": "base"})
        if posted.call_count == before:
            return None
        return dict(json.loads(posted.calls.last.request.content))

    def put(enabled: bool, settings: dict[str, Any]) -> None:
        body = {"enabled": enabled, "settings": settings}
        assert client().put(f"/repos/{rid}/settings", json=body, headers=bearer(token)).is_success

    first = review("h1")
    assert first and any(c["path"] == "infra/main.tf" for c in first["comments"])

    put(True, {"ignore": ["infra/"]})
    second = review("h2")
    assert second and not any(c["path"] == "infra/main.tf" for c in second["comments"])
    assert "- `infra/main.tf`: ignored by settings" in second["body"]
    assert "- Source: dashboard settings" in second["body"]

    put(False, {"ignore": ["infra/"]})
    assert review("h3") is None  # turned off: nothing posted
