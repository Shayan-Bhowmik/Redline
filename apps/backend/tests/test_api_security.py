"""P4-08: API security. Tenant isolation on every dashboard route, rate limiting, input
validation and the CORS allowlist. Runs on SQLite, and on Postgres with TEST_POSTGRES_URL."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_api import make_user, repo, repo_id
from test_auth import bearer, client, env  # noqa: F401  (env: autouse fixture)

from redline import auth, worker
from redline.db import session_scope
from redline.main import allowed_origins, app
from redline.models import Finding, Job, Repository, Review
from redline.settings import preview_origin_regex

ORIGIN = "http://localhost:3000"  # tests/conftest.py sets CORS_ALLOWED_ORIGINS to this
PUBLIC = {  # reachable without signing in, each guarded otherwise (tests in test_auth, test_api)
    ("get", "/auth/github/login"),
    ("get", "/auth/github/callback"),  # state and PKCE
    ("post", "/auth/token"),  # single-use code
    ("post", "/webhook"),  # HMAC signature
}


@dataclass
class World:
    alice: str  # admin of alice/app in installation 2001
    bob: str  # admin of bob/app in installation 2002
    carol: str  # in bob's installation too, but GitHub gives her only bob/other
    bob_repo: int
    bob_review: int


@pytest.fixture
def world(migrated_factory: sessionmaker[Session]) -> World:
    alice = make_user(migrated_factory, 1, [repo(3001, "alice/app", admin=True)], 2001)
    bob = make_user(
        migrated_factory, 2, [repo(3002, "bob/app", True), repo(3003, "bob/other", True)], 2002
    )
    carol = make_user(migrated_factory, 3, [repo(3003, "bob/other", admin=True)], 2002)
    bob_repo = repo_id(bob, "bob/app")
    with session_scope(migrated_factory) as session:
        review = Review(
            repository_id=bob_repo,
            pr_number=7,
            head_sha="b0b",
            status="posted",
            counts={"high": 1},
            created_at=datetime.now(UTC),
        )
        session.add(review)
        session.flush()
        session.add(
            Finding(
                review_id=review.id,
                file="secret.tf",
                line=1,
                rule_id="TF001",
                severity="high",
                message="bob's finding",
                suggestion=None,
            )
        )
        bob_review = review.id
    return World(alice, bob, carol, bob_repo, bob_review)


def probes(w: World) -> dict[tuple[str, str], tuple[str, dict[str, Any]]]:
    """Every signed-in route, aimed at bob's data: route -> (concrete path, request kwargs)."""
    settings = {"json": {"enabled": True, "settings": {"preset": "relaxed"}}}
    return {
        ("get", "/me"): ("/me", {}),
        ("get", "/installations"): ("/installations", {}),
        ("get", "/repos"): ("/repos", {}),
        ("get", "/repos/{repo_id}/settings"): (f"/repos/{w.bob_repo}/settings", {}),
        ("put", "/repos/{repo_id}/settings"): (f"/repos/{w.bob_repo}/settings", settings),
        ("get", "/repos/{repo_id}/reviews"): (f"/repos/{w.bob_repo}/reviews", {}),
        ("get", "/reviews/{review_id}"): (f"/reviews/{w.bob_review}", {}),
        ("get", "/reviews/{review_id}/context"): (f"/reviews/{w.bob_review}/context", {}),
        ("post", "/reviews/{review_id}/rerun"): (f"/reviews/{w.bob_review}/rerun", {}),
        ("get", "/usage"): ("/usage", {}),
        ("get", "/rules"): ("/rules", {}),
        ("get", "/reviews"): ("/reviews", {}),
    }


def test_every_route_is_public_by_design_or_covered_here(world: World) -> None:
    """A new route fails this test until it is added to PUBLIC or to the probes above."""
    routes = {(m, p) for p, ops in app.openapi()["paths"].items() for m in ops}
    assert routes == PUBLIC | set(probes(world))


@pytest.mark.parametrize("intruder", ["alice", "carol"])
def test_cross_tenant_attempts_are_refused(
    world: World, intruder: str, migrated_factory: sessionmaker[Session]
) -> None:
    """Alice (another installation) and carol (bob's installation, not bob/app) get 404 for
    bob's repository and review, and nothing of bob's in their lists."""
    c = client()
    token = getattr(world, intruder)
    for (method, route), (path, kwargs) in probes(world).items():
        response = c.request(method, path, headers=bearer(token), **kwargs)
        if "{" in route:
            assert response.status_code in (403, 404), (route, response.status_code)
        else:
            assert response.status_code == 200, route
            assert "bob/app" not in response.text and "bob's finding" not in response.text, route
    usage = c.get("/usage", headers=bearer(token)).json()
    assert usage["reviews"] == 0 and usage["findings_by_rule"] == {}
    # Nothing changed: bob's settings, and no rerun was queued.
    with session_scope(migrated_factory) as session:
        bobs = session.get_one(Repository, world.bob_repo)
        assert bobs.settings == {}
        assert session.scalars(select(Job)).all() == []
        assert len(session.scalars(select(Review)).all()) == 1


class FilesGone:
    """GitHub as the context route sees it when every file is gone."""

    def installation_token(self, installation_id: int) -> str:
        return "ghs_test"

    def get(self, path: str, token: str, params: Any = None) -> Any:
        request = httpx.Request("GET", path)
        raise httpx.HTTPStatusError("gone", request=request, response=httpx.Response(404))


def test_the_owner_can_use_every_probe(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same requests work for bob, so the refusals above are about tenancy, not typos."""
    monkeypatch.setattr(worker, "github", FilesGone)
    c = client()
    for (method, route), (path, kwargs) in probes(world).items():
        response = c.request(method, path, headers=bearer(world.bob), **kwargs)
        assert response.is_success, (route, response.status_code, response.text)
    assert c.get(f"/reviews/{world.bob_review}", headers=bearer(world.bob)).json()["findings"]


def test_every_signed_in_route_needs_a_token(world: World) -> None:
    c = client()
    for (method, route), (path, kwargs) in probes(world).items():
        for headers in ({}, bearer("not-a-token"), {"Authorization": f"Basic {world.bob}"}):
            response = c.request(method, path, headers=headers, **kwargs)
            assert response.status_code == 401, (route, headers)


# --- rate limiting ---------------------------------------------------------------------------


def test_rate_limit_per_user(world: World) -> None:
    c = client()
    for _ in range(auth.RATE_LIMIT):
        assert c.get("/me", headers=bearer(world.alice)).status_code == 200
    limited = c.get("/repos", headers=bearer(world.alice))
    assert limited.status_code == 429
    assert 1 <= int(limited.headers["Retry-After"]) <= 60
    assert c.get("/me", headers=bearer(world.bob)).status_code == 200  # others unaffected
    assert c.get("/me").status_code == 401  # no token: refused before counting


def test_rate_limiter_window_slides() -> None:
    limiter = auth.RateLimiter(limit=3, window=60)
    assert [limiter.wait(1, t) for t in (0, 10, 20)] == [0, 0, 0]
    assert limiter.wait(1, 30) == 30  # the request at 0 leaves the window at 60
    assert limiter.wait(1, 59.5) == 1
    assert limiter.wait(1, 60) == 0  # 0 has left; 10, 20 and 60 are in the window
    assert limiter.wait(1, 61) == 9
    assert limiter.wait(2, 61) == 0  # per user


# --- input validation ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/repos/abc/settings", {}),
        ("get", "/reviews/1.5", {}),
        ("get", "/repos/{repo}/reviews?limit=1000", {}),
        ("get", "/repos/{repo}/reviews?status=deleted", {}),
        ("get", "/repos/{repo}/reviews?cursor=%00%01", {}),
        ("get", "/usage?range=365d", {}),
        (
            "put",
            "/repos/{repo}/settings",
            {"content": b"{not json", "headers": {"Content-Type": "application/json"}},
        ),
        ("put", "/repos/{repo}/settings", {"json": {"enabled": True}}),
        ("put", "/repos/{repo}/settings", {"json": {"enabled": True, "settings": ["preset"]}}),
        ("put", "/repos/{repo}/settings", {"json": {"enabled": "yes", "settings": {}}}),
        ("put", "/repos/{repo}/settings", {"json": {"enabled": 1, "settings": {}}}),
        (
            "put",
            "/repos/{repo}/settings",
            {"json": {"enabled": True, "settings": {"preset": {"$ne": 1}}}},
        ),
        (
            "put",
            "/repos/{repo}/settings",
            {"json": {"enabled": True, "settings": {"ignore": ["x" * 70_000]}}},
        ),
        ("post", "/auth/token", {"json": {"code": ["a"]}}),
    ],
)
def test_bad_input_is_rejected_cleanly(
    world: World, method: str, path: str, kwargs: dict[str, Any]
) -> None:
    path = path.replace("{repo}", str(world.bob_repo))
    headers = bearer(world.bob) | kwargs.pop("headers", {})
    response = client().request(method, path, headers=headers, **kwargs)
    assert response.status_code in (400, 422), (path, response.status_code, response.text)


@pytest.mark.parametrize("big", [2**31, 2**63, -1, 0])
def test_out_of_range_ids_are_not_found_not_server_errors(world: World, big: int) -> None:
    """IDs past the database's integer range must not reach SQL as an overflow (a 500)."""
    c = client()
    for method, path in [
        ("get", f"/repos/{big}/settings"),
        ("get", f"/repos/{big}/reviews"),
        ("get", f"/reviews/{big}"),
        ("post", f"/reviews/{big}/rerun"),
    ]:
        response = c.request(method, path, headers=bearer(world.bob))
        assert response.status_code in (404, 422), (path, response.status_code)


def test_settings_are_stored_as_sent_not_interpreted(world: World) -> None:
    """Strings that look like code or markup are kept as data and returned unchanged."""
    odd = ["'; DROP TABLE reviews; --", "<script>alert(1)</script>", "../../etc/passwd", "ä/日本"]
    body = {"enabled": True, "settings": {"ignore": odd}}
    c = client()
    assert c.put(
        f"/repos/{world.bob_repo}/settings", json=body, headers=bearer(world.bob)
    ).is_success
    assert c.get(f"/repos/{world.bob_repo}/settings", headers=bearer(world.bob)).json() == body


# --- CORS allowlist --------------------------------------------------------------------------


def preflight(c: TestClient, origin: str, method: str = "GET") -> Any:
    return c.options(
        "/repos",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "authorization",
        },
    )


def test_allowed_origin_may_call_the_api(world: World) -> None:
    c = client()
    response = preflight(c, ORIGIN)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN  # exact, never "*"
    assert "access-control-allow-credentials" not in response.headers
    got = c.get("/repos", headers={**bearer(world.bob), "Origin": ORIGIN})
    assert got.headers["access-control-allow-origin"] == ORIGIN


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "http://localhost:3001",  # another port
        "https://localhost:3000",  # another scheme
        "http://localhost:3000.evil.example",  # prefix trick
        "null",  # sandboxed iframes and file:// pages
    ],
)
def test_disallowed_origins_are_rejected(world: World, origin: str) -> None:
    c = client()
    response = preflight(c, origin)
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers
    # A simple request still runs (CORS is enforced by the browser), but without the header
    # the browser hides the response from the page.
    got = c.get("/repos", headers={**bearer(world.bob), "Origin": origin})
    assert "access-control-allow-origin" not in got.headers


def test_unlisted_methods_are_not_allowed_cross_origin() -> None:
    assert preflight(client(), ORIGIN, "DELETE").status_code == 400


@pytest.mark.parametrize(
    ("setting", "origins"),
    [
        (None, []),  # unset: no browser origin allowed
        ("", []),
        ("*", []),  # a wildcard is ignored, never honored
        (
            "https://app.example, https://app.example/ ,*",
            ["https://app.example", "https://app.example"],
        ),
    ],
)
def test_allowlist_setting(
    monkeypatch: pytest.MonkeyPatch, setting: str | None, origins: list[str]
) -> None:
    if setting is None:
        monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("CORS_ALLOWED_ORIGINS", setting)
    assert allowed_origins() == origins


# --- Vercel preview origins (P6-06) ---------------------------------------------------------

SCOPE = "shayan-bhowmiks-projects"


def preview_app(monkeypatch: pytest.MonkeyPatch, project: str, scope: str) -> TestClient:
    """The same middleware settings as redline.main, built with these preview settings."""
    monkeypatch.setenv("CORS_PREVIEW_VERCEL_PROJECT", project)
    monkeypatch.setenv("CORS_PREVIEW_VERCEL_SCOPE", scope)
    web = FastAPI()
    web.add_middleware(
        CORSMiddleware,
        allow_origins=[],
        allow_origin_regex=preview_origin_regex(branches=True),
        allow_methods=["GET"],
        allow_headers=["Authorization"],
    )
    web.get("/ping")(lambda: {"ok": True})
    return TestClient(web)


@pytest.mark.parametrize(
    ("origin", "allowed"),
    [
        (f"https://redline-dashboard-a1b2c3d4e-{SCOPE}.vercel.app", True),  # per-commit preview
        (f"https://redline-dashboard-git-main-{SCOPE}.vercel.app", True),  # branch URL (P7-09)
        (f"https://redline-dashboard-git-chore-p7-33d21f-{SCOPE}.vercel.app", True),  # shortened
        (f"https://redline-dashboard-git-{SCOPE}.vercel.app", False),  # no branch part
        (f"https://redline-dashboard-a1b2c3d4e-x-{SCOPE}.vercel.app", False),
        (f"https://other-app-a1b2c3d4e-{SCOPE}.vercel.app", False),  # another project of ours
        (f"http://redline-dashboard-a1b2c3d4e-{SCOPE}.vercel.app", False),  # not HTTPS
        (f"https://redline-dashboard-a1b2c3d4e-{SCOPE}.vercel.app.evil.example", False),
        (f"https://redline-dashboard-a1b2c3d4ex{SCOPE}.vercel.app", False),  # dots and dashes
    ],
)
def test_only_this_projects_previews_are_allowed(
    monkeypatch: pytest.MonkeyPatch, origin: str, allowed: bool
) -> None:
    client = preview_app(monkeypatch, "redline-dashboard", SCOPE)
    preflight = client.options(
        "/ping", headers={"Origin": origin, "Access-Control-Request-Method": "GET"}
    )
    assert (preflight.headers.get("access-control-allow-origin") == origin) is allowed


def test_no_preview_origins_unless_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CORS_PREVIEW_VERCEL_PROJECT", raising=False)
    monkeypatch.delenv("CORS_PREVIEW_VERCEL_SCOPE", raising=False)
    assert preview_origin_regex(branches=True) is None


def test_app_uses_the_preview_pattern() -> None:
    cors = next(
        m for m in app.user_middleware if getattr(m.cls, "__name__", "") == "CORSMiddleware"
    )
    assert "allow_origin_regex" in cors.kwargs
