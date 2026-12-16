from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import ForeignKey, String, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import QueuePool

from redline import models  # noqa: F401  (registers the tables on Base.metadata)
from redline.db import Base, database_url, make_engine, session_scope

AlembicConfig = Callable[[str], Config]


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


def test_migrations_upgrade_and_downgrade(database: str, alembic_config: AlembicConfig) -> None:
    url = database  # SQLite, or Postgres when TEST_POSTGRES_URL is set
    config = alembic_config(url)
    head = ScriptDirectory.from_config(config).get_current_head()

    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
    assert version == head

    with engine.connect() as conn:
        # The models and the migrations describe the same schema (what `alembic check` tests).
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []

    command.downgrade(config, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM alembic_version").scalar() == 0
    engine.dispose()


def test_migrations_render_postgres_sql_offline(alembic_config: AlembicConfig) -> None:
    # Offline mode emits SQL without a server, proving the migrations compile for Postgres.
    config = alembic_config("postgresql+psycopg://user:pass@localhost/redline")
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


def test_postgres_engine_pool_stays_below_the_pooler_limit() -> None:
    # Supabase's session-mode pooler allows 15 server connections per role on Free (P6-03).
    engine = make_engine("postgresql+psycopg://user:pass@localhost/redline")
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() + engine.pool._max_overflow == 10
    assert engine.pool._pre_ping
