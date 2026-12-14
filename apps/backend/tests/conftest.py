from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from redline.db import make_engine, session_factory

BACKEND = Path(__file__).resolve().parents[1]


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
