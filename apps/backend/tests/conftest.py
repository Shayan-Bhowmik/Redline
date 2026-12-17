import base64
import json
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.orm import Session, sessionmaker

from redline.db import make_engine, session_factory
from redline.github_app import API_URL, GitHubApp, make_http

BACKEND = Path(__file__).resolve().parents[1]
TOKEN_URL = f"{API_URL}/app/installations/42/access_tokens"  # installation 42 in every test


@pytest.fixture(scope="module")
def private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()


# Placeholder values that pass redline.settings.check(); never real secrets.
TEST_SETTINGS = {
    "GITHUB_APP_CLIENT_ID": "Iv23liTEST",
    "GITHUB_APP_SLUG": "redline-test",
    "GITHUB_WEBHOOK_SECRET": "test-webhook-secret",
    "GITHUB_APP_CLIENT_SECRET": "test-client-secret",
    "AUTH_TOKEN_SECRET": "test-auth-token-secret-0123456789abcdef",
    "API_PUBLIC_URL": "http://127.0.0.1:8000",
    "DASHBOARD_URL": "http://localhost:3000",
    "CORS_ALLOWED_ORIGINS": "http://localhost:3000",
}


@pytest.fixture
def valid_settings(monkeypatch: pytest.MonkeyPatch, private_key: str) -> dict[str, str]:
    """Every setting the startup check needs; values a test already set are kept."""
    values = {
        **TEST_SETTINGS,
        "GITHUB_APP_PRIVATE_KEY_BASE64": base64.b64encode(private_key.encode()).decode(),
    }
    for name, value in values.items():
        if not os.environ.get(name):
            monkeypatch.setenv(name, value)
    return {name: os.environ[name] for name in values}


@pytest.fixture
def github(private_key: str) -> Iterator[tuple[GitHubApp, respx.MockRouter]]:
    """The app wired to a respx router; any request without a matching route fails the test."""
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    with respx.mock(assert_all_mocked=True) as router, make_http() as http:
        router.post(TOKEN_URL).mock(
            return_value=httpx.Response(201, json={"token": "ghs_test", "expires_at": expires})
        )
        yield GitHubApp("Iv23liTEST", private_key, http), router


AlembicConfig = Callable[[str], Config]


@pytest.fixture
def alembic_config(monkeypatch: pytest.MonkeyPatch) -> AlembicConfig:
    """Returns a function giving an Alembic config that migrates the database at `url`."""

    def make(url: str) -> Config:
        monkeypatch.setenv("DATABASE_URL", url)
        config = Config(toml_file=str(BACKEND / "pyproject.toml"))
        config.set_main_option("script_location", str(BACKEND / "migrations"))
        return config

    return make


# A throwaway Postgres (postgresql+psycopg://...) to run the database tests on instead of
# SQLite; every test wipes its public schema. See docs/testing.md.
TEST_POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
# Read when redline.main is imported, like on a real server; set before any test imports it.
os.environ.setdefault("CORS_ALLOWED_ORIGINS", "http://localhost:3000")


@pytest.fixture
def database(tmp_path: Path) -> str:
    """The URL of an empty database: a new SQLite file, or the test Postgres wiped clean."""
    if not TEST_POSTGRES_URL:
        return f"sqlite:///{tmp_path / 'app.db'}"
    engine = make_engine(TEST_POSTGRES_URL)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP SCHEMA public CASCADE")
        conn.exec_driver_sql("CREATE SCHEMA public")
    engine.dispose()
    return TEST_POSTGRES_URL


@pytest.fixture
def migrated_factory(
    database: str, alembic_config: AlembicConfig
) -> Iterator[sessionmaker[Session]]:
    """The empty database migrated to head; also what the app's session_factory() returns."""
    url = database
    command.upgrade(alembic_config(url), "head")
    session_factory.cache_clear()
    engine = make_engine(url)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()
    session_factory.cache_clear()


SANDBOX = "Shayan-Bhowmik/redline-sandbox"
BOT_SLUG = "redline-test"


def thread_node(
    path: str,
    line: int | None,
    rule: str,
    *,
    id: str = "T1",
    author: str = BOT_SLUG,
    resolved: bool = False,
    outdated: bool | None = None,
) -> dict[str, Any]:
    """One `reviewThreads` node as GitHub's GraphQL API returns it."""
    body = f"**{rule}** (high): text\n\n<!-- redline:{rule} -->"
    return {
        "id": id,
        "isResolved": resolved,
        "isOutdated": line is None if outdated is None else outdated,
        "path": path,
        "line": line,
        "comments": {"nodes": [{"body": body, "author": {"login": author}}]},
    }


@dataclass
class PullRequestState:
    reviews: list[dict[str, Any]] = field(default_factory=list)
    threads: list[dict[str, Any]] = field(default_factory=list)
    resolved: list[str] = field(default_factory=list)  # thread IDs the app resolved
    fail_resolve: bool = False


@pytest.fixture
def pr_state(
    github: tuple[GitHubApp, respx.MockRouter],
    monkeypatch: pytest.MonkeyPatch,
    migrated_factory: sessionmaker[Session],
) -> Callable[[int], PullRequestState]:
    """Fakes a pull request's earlier reviews (REST) and review threads (GraphQL). Also gives
    the worker an empty migrated database to save its reviews in."""
    monkeypatch.setenv("GITHUB_APP_SLUG", BOT_SLUG)
    _, router = github

    def make(pr: int) -> PullRequestState:
        state = PullRequestState()
        router.get(f"{API_URL}/repos/{SANDBOX}/pulls/{pr}/reviews").mock(
            side_effect=lambda request: httpx.Response(200, json=state.reviews)
        )

        def graphql(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            if "resolveReviewThread" in body["query"]:
                if state.fail_resolve:
                    return httpx.Response(
                        200, json={"errors": [{"message": "Resource not accessible"}]}
                    )
                state.resolved.append(body["variables"]["id"])
                return httpx.Response(
                    200, json={"data": {"resolveReviewThread": {"thread": {"id": "x"}}}}
                )
            page = {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": state.threads,
            }
            return httpx.Response(
                200, json={"data": {"repository": {"pullRequest": {"reviewThreads": page}}}}
            )

        router.post(f"{API_URL}/graphql").mock(side_effect=graphql)
        return state

    return make
