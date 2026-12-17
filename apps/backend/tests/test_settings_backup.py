"""P6-10: repository settings export and re-import (scripts/settings_backup.py)."""

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_scope
from redline.models import Installation, Repository

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "settings_backup.py"
spec = importlib.util.spec_from_file_location("settings_backup", SCRIPT)
assert spec and spec.loader
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)

STRICT = {"preset": "strict", "rules": {"TF001": False}, "ignore": ["legacy/**"]}


def seed(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as session:
        inst = Installation(
            github_installation_id=1, account_login="octo", created_at=datetime.now(UTC)
        )
        session.add(inst)
        session.flush()
        session.add_all(
            [
                Repository(
                    github_repo_id=11,
                    installation_id=inst.id,
                    full_name="octo/infra",
                    enabled=True,
                    settings=STRICT,
                ),
                Repository(
                    github_repo_id=12,
                    installation_id=inst.id,
                    full_name="octo/app",
                    enabled=False,
                    settings={},
                ),
            ]
        )


def state(factory: sessionmaker[Session]) -> dict[int, tuple[bool, dict[str, Any]]]:
    with session_scope(factory) as session:
        return {
            r.github_repo_id: (r.enabled, r.settings) for r in session.scalars(select(Repository))
        }


def wipe(factory: sessionmaker[Session]) -> None:
    """What a lost or reset database looks like after the repositories sync again."""
    with session_scope(factory) as session:
        for r in session.scalars(select(Repository)):
            r.enabled, r.settings = True, {}


def test_export_and_import_round_trip(
    migrated_factory: sessionmaker[Session], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(migrated_factory)
    before = state(migrated_factory)
    file = tmp_path / "settings.json"

    assert backup.main(["export", str(file)]) == 0  # the CLI, against DATABASE_URL
    data = json.loads(file.read_text(encoding="utf-8"))
    assert [r["full_name"] for r in data["repositories"]] == ["octo/app", "octo/infra"]

    wipe(migrated_factory)
    assert state(migrated_factory) != before
    assert backup.main(["import", str(file)]) == 0
    assert state(migrated_factory) == before
    assert "restored 2 repositories" in capsys.readouterr().out


def test_unknown_repositories_are_skipped_and_named(
    migrated_factory: sessionmaker[Session],
) -> None:
    seed(migrated_factory)
    data = backup.export_settings(migrated_factory)
    data["repositories"].append(
        {"github_repo_id": 99, "full_name": "octo/gone", "enabled": True, "settings": {}}
    )
    assert backup.import_settings(migrated_factory, data) == (2, ["octo/gone"])


@pytest.mark.parametrize(
    "broken",
    [
        {"version": 2, "repositories": []},
        {"version": 1, "repositories": "nope"},
        {"version": 1, "repositories": [{"github_repo_id": "11", "enabled": True, "settings": {}}]},
        {
            "version": 1,
            "repositories": [
                {"github_repo_id": 11, "enabled": True, "settings": {"preset": "loud"}}
            ],
        },
    ],
)
def test_invalid_backup_changes_nothing(
    migrated_factory: sessionmaker[Session], broken: dict[str, Any]
) -> None:
    seed(migrated_factory)
    before = state(migrated_factory)
    # A valid first entry must not be applied when a later one is broken.
    if isinstance(broken["repositories"], list):
        broken["repositories"].insert(
            0, {"github_repo_id": 12, "full_name": "octo/app", "enabled": True, "settings": STRICT}
        )
    with pytest.raises(ValueError):
        backup.import_settings(migrated_factory, broken)
    assert state(migrated_factory) == before


def test_cli_reports_a_bad_file_and_exits_1(
    migrated_factory: sessionmaker[Session], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "bad.json"
    file.write_text("{not json", encoding="utf-8")
    assert backup.main(["import", str(file)]) == 1
    assert "nothing changed" in capsys.readouterr().out
