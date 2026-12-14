from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import ForeignKey, String, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from redline.db import database_url, make_engine, session_scope

BACKEND = Path(__file__).resolve().parents[1]


def alembic_config(monkeypatch: pytest.MonkeyPatch, url: str) -> Config:
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(toml_file=str(BACKEND / "pyproject.toml"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    return config


# Test-only tables on their own metadata, so they never leak into the app's models.
class ScratchBase(DeclarativeBase):
    pass


class Parent(ScratchBase):
    __tablename__ = "test_parent"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))


class Child(ScratchBase):
    __tablename__ = "test_child"
    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("test_parent.id"))


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    """A clean SQLite file per test: tables created, then dropped and disposed."""
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    ScratchBase.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    ScratchBase.metadata.drop_all(engine)
    assert inspect(engine).get_table_names() == []
    engine.dispose()


def test_migrations_upgrade_and_downgrade_on_fresh_sqlite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'fresh.db'}"
    config = alembic_config(monkeypatch, url)
    head = ScriptDirectory.from_config(config).get_current_head()

    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
    assert version == head

    command.downgrade(config, "base")
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM alembic_version").scalar() == 0
    engine.dispose()


def test_migrations_render_postgres_sql_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    # Offline mode emits SQL without a server, proving the migrations compile for Postgres.
    config = alembic_config(monkeypatch, "postgresql+psycopg://user:pass@localhost/redline")
    command.upgrade(config, "head", sql=True)


def test_session_scope_commits(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as session:
        session.add(Parent(name="kept"))
    with session_scope(factory) as session:
        assert session.scalars(select(Parent.name)).all() == ["kept"]


def test_session_scope_rolls_back_on_error(factory: sessionmaker[Session]) -> None:
    with pytest.raises(RuntimeError), session_scope(factory) as session:
        session.add(Parent(name="discarded"))
        session.flush()
        raise RuntimeError("boom")
    with session_scope(factory) as session:
        assert session.scalars(select(Parent)).all() == []


def test_foreign_keys_enforced_on_sqlite(factory: sessionmaker[Session]) -> None:
    with pytest.raises(IntegrityError), session_scope(factory) as session:
        session.add(Child(parent_id=999))


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        (None, "sqlite:///./redline.db"),
        ("sqlite:////tmp/x.db", "sqlite:////tmp/x.db"),
        ("postgresql://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"),
        ("postgres://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ],
)
def test_database_url(monkeypatch: pytest.MonkeyPatch, env: str | None, expected: str) -> None:
    if env is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", env)
    assert database_url() == expected
