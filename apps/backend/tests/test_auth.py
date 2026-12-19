"""P4-03: GitHub sign-in with state and PKCE, a single-use handoff code, and short-lived signed
tokens. GitHub is faked with respx. Runs on SQLite, and on Postgres with TEST_POSTGRES_URL."""

import base64
import hashlib
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from redline import auth
from redline.db import session_scope
from redline.github_app import API_URL
from redline.main import app
from redline.models import LoginCode, User

KEY = "k" * 40  # test signing key
CLIENT_SECRET = "test-client-secret"  # noqa: S105 - fake value for the fake GitHub
GITHUB_TOKEN = "ghu_" + "x" * 36  # noqa: S105 - fake user token GitHub "returns"
CALLBACK = "http://127.0.0.1:8000/auth/github/callback"


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch, migrated_factory: sessionmaker[Session]) -> None:
    monkeypatch.setenv("GITHUB_APP_CLIENT_ID", "Iv23liTEST")
    monkeypatch.setenv("GITHUB_APP_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("AUTH_TOKEN_SECRET", KEY)
    monkeypatch.setenv("API_PUBLIC_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("DASHBOARD_URL", "http://localhost:3000")
    monkeypatch.setattr(auth, "_limiter", auth.RateLimiter(auth.RATE_LIMIT, 60))  # per test


@pytest.fixture
def github() -> Iterator[respx.MockRouter]:
    """GitHub's token exchange and /user; any other request fails the test."""
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        router.post(auth.EXCHANGE_URL).respond(
            200, json={"access_token": GITHUB_TOKEN, "token_type": "bearer"}
        )
        router.get(f"{API_URL}/user").respond(
            200, json={"id": 583231, "login": "octocat", "avatar_url": "https://a/1.png"}
        )
        router.get(f"{API_URL}/user/installations").respond(
            200, json={"total_count": 0, "installations": []}
        )
        yield router


def client() -> TestClient:
    return TestClient(app, follow_redirects=False)


def start(c: TestClient) -> dict[str, str]:
    """Begin a sign-in; GitHub's authorize query parameters."""
    response = c.get("/auth/github/login")
    assert response.status_code == 302
    url = urlsplit(response.headers["location"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == auth.AUTHORIZE_URL
    return {k: v[0] for k, v in parse_qs(url.query).items()}


def sign_in(c: TestClient) -> str:
    """The whole flow; the one-time code the dashboard receives."""
    query = start(c)
    response = c.get("/auth/github/callback", params={"code": "gh-code", "state": query["state"]})
    assert response.status_code == 302, response.text
    target = urlsplit(response.headers["location"])
    assert (
        f"{target.scheme}://{target.netloc}{target.path}" == "http://localhost:3000/auth/callback"
    )
    return str(parse_qs(target.query)["code"][0])


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_login_redirects_to_github_with_state_and_pkce() -> None:
    c = client()
    response = c.get("/auth/github/login")
    query = start(client())
    assert query["client_id"] == "Iv23liTEST"
    assert query["redirect_uri"] == CALLBACK
    assert query["code_challenge_method"] == "S256"
    assert len(query["state"]) >= 40 and query["allow_signup"] == "false"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/auth/github" in cookie
    assert "max-age=600" in cookie
    assert start(client())["state"] != query["state"]  # fresh every time


def test_sign_in_end_to_end(
    github: respx.MockRouter,
    migrated_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    c = client()
    query = start(c)
    verifier = c.cookies["redline_oauth"].split(".", 1)[1]
    response = c.get("/auth/github/callback", params={"code": "gh-code", "state": query["state"]})
    assert response.status_code == 302
    assert "redline_oauth" not in c.cookies  # the flow cookie is cleared
    code = parse_qs(urlsplit(response.headers["location"]).query)["code"][0]

    # The code exchange proves the verifier matches the challenge sent to GitHub.
    sent = parse_qs(github.calls[0].request.content.decode())
    assert sent["client_secret"] == [CLIENT_SECRET] and sent["code"] == ["gh-code"]
    assert sent["redirect_uri"] == [CALLBACK] and sent["code_verifier"] == [verifier]
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    assert query["code_challenge"] == digest.decode()
    assert github.calls[1].request.headers["authorization"] == f"Bearer {GITHUB_TOKEN}"

    issued = c.post("/auth/token", json={"code": code})
    assert issued.status_code == 200
    body = issued.json()
    assert (body["token_type"], body["expires_in"]) == ("Bearer", 3600)
    me = c.get("/me", headers=bearer(body["token"]))
    assert me.status_code == 200
    assert me.json()["login"] == "octocat" and me.json()["avatar_url"] == "https://a/1.png"

    with session_scope(migrated_factory) as session:
        user = session.scalars(select(User)).one()
        assert (user.github_id, user.login) == (583231, "octocat")
        assert session.scalars(select(LoginCode)).all() == []  # used up
    for secret in (GITHUB_TOKEN, code, body["token"], CLIENT_SECRET, verifier):
        assert secret not in caplog.text


PREVIEW = "https://redline-dashboard-a1b2c3d4e-shayan-bhowmiks-projects.vercel.app"


@pytest.mark.parametrize(
    ("return_to", "lands_on"),
    [
        (PREVIEW, PREVIEW),  # a per-commit preview of this project (P7-09)
        (None, "http://localhost:3000"),
        # branch URLs can be copied by another account, so sign-in never returns there
        (
            "https://redline-dashboard-git-main-shayan-bhowmiks-projects.vercel.app",
            "http://localhost:3000",
        ),
        ("https://evil.example", "http://localhost:3000"),
        (PREVIEW + ".evil.example", "http://localhost:3000"),
    ],
)
def test_sign_in_returns_only_to_a_commit_preview(
    github: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    return_to: str | None,
    lands_on: str,
) -> None:
    monkeypatch.setenv("CORS_PREVIEW_VERCEL_PROJECT", "redline-dashboard")
    monkeypatch.setenv("CORS_PREVIEW_VERCEL_SCOPE", "shayan-bhowmiks-projects")
    c = client()
    query = parse_qs(
        urlsplit(
            c.get(
                "/auth/github/login", params={"return_to": return_to} if return_to else {}
            ).headers["location"]
        ).query
    )
    response = c.get(
        "/auth/github/callback", params={"code": "gh-code", "state": query["state"][0]}
    )
    assert response.headers["location"].startswith(lands_on + "/auth/callback?code=")
    assert "redline_return" not in c.cookies


def test_a_later_sign_in_from_production_forgets_the_preview(
    github: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CORS_PREVIEW_VERCEL_PROJECT", "redline-dashboard")
    monkeypatch.setenv("CORS_PREVIEW_VERCEL_SCOPE", "shayan-bhowmiks-projects")
    c = client()
    c.get("/auth/github/login", params={"return_to": PREVIEW})
    assert PREVIEW in c.cookies["redline_return"]  # stored quoted, read back unquoted
    query = start(c)  # started again from production, within ten minutes
    response = c.get("/auth/github/callback", params={"code": "gh-code", "state": query["state"]})
    assert response.headers["location"].startswith("http://localhost:3000/auth/callback?code=")


def test_second_sign_in_updates_the_same_user(
    github: respx.MockRouter, migrated_factory: sessionmaker[Session]
) -> None:
    sign_in(client())
    github.get(f"{API_URL}/user").respond(200, json={"id": 583231, "login": "octo-renamed"})
    sign_in(client())
    with session_scope(migrated_factory) as session:
        assert session.scalars(select(User.login)).all() == ["octo-renamed"]


@pytest.mark.parametrize(
    "tamper",
    [
        lambda c, state: {"code": "gh-code", "state": state + "x"},  # wrong state
        lambda c, state: {"code": "gh-code"},  # no state
        lambda c, state: c.cookies.clear() or {"code": "gh-code", "state": state},  # no cookie
    ],
    ids=["wrong-state", "missing-state", "missing-cookie"],
)
def test_invalid_state_rejected_before_github_is_called(
    github: respx.MockRouter, tamper: object
) -> None:
    c = client()
    state = start(c)["state"]
    params = tamper(c, state)  # type: ignore[operator]
    response = c.get("/auth/github/callback", params=params)
    assert response.status_code == 400
    assert "invalid sign-in state" in response.text
    assert not github.calls  # the code is never exchanged


def test_state_from_another_browser_rejected(github: respx.MockRouter) -> None:
    """CSRF: an attacker's own valid state does not work with the victim's cookie."""
    attacker, victim = client(), client()
    attacker_state = start(attacker)["state"]
    start(victim)
    response = victim.get("/auth/github/callback", params={"code": "x", "state": attacker_state})
    assert response.status_code == 400
    assert not github.calls


def test_github_rejecting_the_code(github: respx.MockRouter) -> None:
    github.post(auth.EXCHANGE_URL).respond(200, json={"error": "bad_verification_code"})
    c = client()
    state = start(c)["state"]
    response = c.get("/auth/github/callback", params={"code": "old", "state": state})
    assert response.status_code == 400
    assert len(github.calls) == 1  # no /user call


def test_github_unreachable(github: respx.MockRouter) -> None:
    github.post(auth.EXCHANGE_URL).mock(side_effect=httpx.ConnectError("down"))
    c = client()
    state = start(c)["state"]
    assert c.get("/auth/github/callback", params={"code": "x", "state": state}).status_code == 502


def test_handoff_code_works_once(github: respx.MockRouter) -> None:
    c = client()
    code = sign_in(c)
    assert c.post("/auth/token", json={"code": code}).status_code == 200
    assert c.post("/auth/token", json={"code": code}).status_code == 400
    assert c.post("/auth/token", json={"code": "made-up"}).status_code == 400


def test_handoff_code_expires_after_60_seconds(
    github: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = client()
    code = sign_in(c)
    later = datetime.now(UTC) + timedelta(seconds=61)
    monkeypatch.setattr(auth, "_now", lambda: later)
    response = c.post("/auth/token", json={"code": code})
    assert response.status_code == 400 and "expired" in response.text
    # Expired codes are also deleted: a retry does not get a different answer later.
    assert c.post("/auth/token", json={"code": code}).status_code == 400


def token_for(user_id: int = 1, **changes: object) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "iss": auth.ISSUER,
        "aud": auth.AUDIENCE,
        "iat": now,
        "exp": now + timedelta(hours=1),
    } | changes
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, KEY, algorithm="HS256")


@pytest.mark.parametrize(
    "token",
    [
        token_for(exp=datetime.now(UTC) - timedelta(seconds=1)),  # expired
        token_for(aud="someone-else"),
        token_for(iss="someone-else"),
        token_for(exp=None),  # no expiry at all
        jwt.encode(
            {"sub": "1", "iss": auth.ISSUER, "aud": auth.AUDIENCE, "iat": 0, "exp": 4102444800},
            "y" * 40,
            algorithm="HS256",
        ),  # other key
        token_for()[:-2] + "AA",  # tampered signature
        jwt.encode(
            {"sub": "1", "iss": auth.ISSUER, "aud": auth.AUDIENCE, "iat": 0, "exp": 4102444800},
            "",
            algorithm="none",
        ),  # unsigned
        "not-a-token",
    ],
    ids=["expired", "audience", "issuer", "no-exp", "other-key", "tampered", "alg-none", "garbage"],
)
def test_bad_tokens_rejected(github: respx.MockRouter, token: str) -> None:
    sign_in(client())  # user 1 exists
    response = client().get("/me", headers=bearer(token))
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_valid_token_for_deleted_user_rejected(
    github: respx.MockRouter, migrated_factory: sessionmaker[Session]
) -> None:
    sign_in(client())
    assert client().get("/me", headers=bearer(token_for())).status_code == 200
    with session_scope(migrated_factory) as session:
        session.execute(delete(User))
    assert client().get("/me", headers=bearer(token_for())).status_code == 401


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer"}]
)
def test_missing_token_rejected(headers: dict[str, str]) -> None:
    assert client().get("/me", headers=headers).status_code == 401


@pytest.mark.parametrize(
    "name",
    ["GITHUB_APP_CLIENT_ID", "GITHUB_APP_CLIENT_SECRET", "API_PUBLIC_URL", "DASHBOARD_URL"],
)
def test_missing_configuration_fails_closed(
    github: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    c = client()
    state = start(c)["state"]
    monkeypatch.delenv(name)
    response = c.get("/auth/github/callback", params={"code": "x", "state": state})
    assert response.status_code == 500


@pytest.mark.parametrize("key", ["", "short-key"])
def test_weak_or_missing_signing_key_fails_closed(
    github: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    c = client()
    code = sign_in(c)
    monkeypatch.setenv("AUTH_TOKEN_SECRET", key)
    assert c.post("/auth/token", json={"code": code}).status_code == 500
