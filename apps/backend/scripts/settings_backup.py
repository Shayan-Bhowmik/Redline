"""Back up and restore repository settings (P6-10). The free Supabase plan has no automatic
backups, and the settings are the only data a person typed in; reviews can be produced again.

Run from apps/backend, with DATABASE_URL set (as for the app):

  uv run python scripts/settings_backup.py export <file.json>
  uv run python scripts/settings_backup.py import <file.json>

Export writes every repository's on/off switch and settings. Import checks the whole file
first and changes nothing if any entry is invalid; then, in one transaction, it restores the
repositories it finds by GitHub repository ID. Repositories missing from the database (not
synced yet: sign in to the dashboard first) are listed and skipped; repositories missing from
the file are left as they are. Never prints the database URL.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from redline.config import MAX_CONFIG_BYTES, validate
from redline.db import session_factory, session_scope
from redline.models import Repository

VERSION = 1


def export_settings(factory: sessionmaker[Session]) -> dict[str, Any]:
    with session_scope(factory) as session:
        repos = session.scalars(select(Repository).order_by(Repository.full_name))
        entries = [
            {
                "github_repo_id": r.github_repo_id,
                "full_name": r.full_name,
                "enabled": r.enabled,
                "settings": r.settings,
            }
            for r in repos
        ]
    return {
        "version": VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "repositories": entries,
    }


def problems(data: Any) -> list[str]:
    """Everything wrong with a backup file; empty when it can be imported."""
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return [f"not a version {VERSION} settings backup"]
    entries = data.get("repositories")
    if not isinstance(entries, list):
        return ["`repositories` must be a list"]
    found = []
    for i, e in enumerate(entries):
        where = f"entry {i}"
        if not isinstance(e, dict):
            found.append(f"{where}: not an object")
            continue
        where = f"entry {i} ({e.get('full_name', '?')})"
        if type(e.get("github_repo_id")) is not int or type(e.get("enabled")) is not bool:
            found.append(f"{where}: needs an integer github_repo_id and a boolean enabled")
        settings = e.get("settings")
        if not isinstance(settings, dict) or len(json.dumps(settings)) > MAX_CONFIG_BYTES:
            found.append(f"{where}: settings must be an object under 64 KB")
            continue
        found += [f"{where}: {p}" for p in validate(settings)[1]]  # the dashboard's own check
    return found


def import_settings(factory: sessionmaker[Session], data: Any) -> tuple[int, list[str]]:
    """Restore a checked backup. Returns (repositories updated, full names not found)."""
    found = problems(data)
    if found:
        raise ValueError("; ".join(found))
    updated, missing = 0, []
    with session_scope(factory) as session:
        for e in data["repositories"]:
            repo = session.scalar(
                select(Repository).where(Repository.github_repo_id == e["github_repo_id"])
            )
            if repo is None:
                missing.append(str(e.get("full_name", e["github_repo_id"])))
                continue
            repo.enabled, repo.settings = e["enabled"], e["settings"]
            updated += 1
    return updated, missing


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("export", "import"):
        print(__doc__)
        return 2
    command, path = argv[0], Path(argv[1])
    factory = session_factory()
    if command == "export":
        backup = export_settings(factory)
        path.write_text(json.dumps(backup, indent=2) + "\n", encoding="utf-8")
        print(f"exported {len(backup['repositories'])} repositories to {path}")
        return 0
    try:
        updated, missing = import_settings(factory, json.loads(path.read_text(encoding="utf-8")))
    except ValueError as exc:  # includes invalid JSON; nothing was changed
        print(f"not imported, nothing changed: {exc}")
        return 1
    print(f"restored {updated} repositories")
    for name in missing:
        print(f"skipped {name}: not in the database (sign in to the dashboard to sync it)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
