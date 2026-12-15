"""Who may see and change what (FR-25), refreshed from GitHub at every sign-in.

GitHub lists only the installations and repositories the user has explicit access to (owner,
collaborator or through an organization). Repository admins may change Redline's settings.
"""

from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import delete
from sqlalchemy.orm import Session

from redline.github_app import get_all
from redline.models import UserInstallation, UserRepository
from redline.store import upsert_installation, upsert_repository

Access = list[tuple[dict[str, Any], list[dict[str, Any]]]]  # installation, its repositories


def fetch_access(http: httpx.Client, user_token: str) -> Access:
    installations = get_all(http, "/user/installations", user_token, "installations")
    return [
        (
            i,
            get_all(
                http, f"/user/installations/{i['id']}/repositories", user_token, "repositories"
            ),
        )
        for i in installations
    ]


def sync_access(session: Session, user_id: int, access: Access, now: datetime) -> None:
    """Replace the user's links with what GitHub says now, so lost access is removed too."""
    session.execute(delete(UserRepository).where(UserRepository.user_id == user_id))
    session.execute(delete(UserInstallation).where(UserInstallation.user_id == user_id))
    for found, repos in access:
        account = found.get("account") or {}
        installation = upsert_installation(
            session, found["id"], account.get("login") or account.get("slug") or "", now
        )
        installation.status = "suspended" if found.get("suspended_at") else "active"
        session.add(UserInstallation(user_id=user_id, installation_id=installation.id))
        for repo in repos:
            row = upsert_repository(session, repo["id"], repo["full_name"], installation.id)
            admin = bool((repo.get("permissions") or {}).get("admin"))
            session.add(UserRepository(user_id=user_id, repository_id=row.id, can_admin=admin))
