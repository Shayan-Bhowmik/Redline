from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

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


@pytest.fixture
def migrated_factory(
    tmp_path: Path, alembic_config: AlembicConfig
) -> Iterator[sessionmaker[Session]]:
    """A fresh SQLite file migrated to head; also what the app's session_factory() returns."""
    url = f"sqlite:///{tmp_path / 'app.db'}"
    command.upgrade(alembic_config(url), "head")
    session_factory.cache_clear()
    engine = make_engine(url)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()
    session_factory.cache_clear()
