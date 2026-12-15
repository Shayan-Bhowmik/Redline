"""Dashboard API for installations, repositories and their settings (FR-20, FR-21, FR-25).

Every query goes through the signed-in user's own links (user_installations,
user_repositories), so another tenant's rows are never found: they answer 404, not 403.
"""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from redline.auth import current_user
from redline.config import MAX_CONFIG_BYTES, validate
from redline.db import session_factory, session_scope
from redline.models import Installation, Repository, User, UserInstallation, UserRepository

router = APIRouter()
SessionFactory = Annotated[sessionmaker[Session], Depends(session_factory)]
SignedIn = Annotated[User, Depends(current_user)]


class InstallationOut(BaseModel):
    id: int
    account_login: str
    status: str


class RepositoryOut(BaseModel):
    id: int
    full_name: str
    installation_id: int
    enabled: bool
    can_admin: bool  # may change the settings


class SettingsBody(BaseModel):
    enabled: bool
    settings: dict[str, Any]  # same keys as .redline.yml, checked by config.validate


@router.get("/installations")
def installations(user: SignedIn, factory: SessionFactory) -> list[InstallationOut]:
    with session_scope(factory) as session:
        rows = session.scalars(
            select(Installation)
            .join(UserInstallation, UserInstallation.installation_id == Installation.id)
            .where(UserInstallation.user_id == user.id)
            .order_by(Installation.account_login)
        )
        return [
            InstallationOut(id=i.id, account_login=i.account_login, status=i.status) for i in rows
        ]


@router.get("/repos")
def repositories(user: SignedIn, factory: SessionFactory) -> list[RepositoryOut]:
    with session_scope(factory) as session:
        rows = session.execute(
            select(Repository, UserRepository.can_admin)
            .join(UserRepository, UserRepository.repository_id == Repository.id)
            .where(UserRepository.user_id == user.id)
            .order_by(Repository.full_name)
        )
        return [
            RepositoryOut(
                id=r.id,
                full_name=r.full_name,
                installation_id=r.installation_id,
                enabled=r.enabled,
                can_admin=admin,
            )
            for r, admin in rows
        ]


def _own(session: Session, user: User, repo_id: int) -> tuple[Repository, bool]:
    """The user's repository and whether they administer it; 404 if they cannot see it."""
    row = session.execute(
        select(Repository, UserRepository.can_admin)
        .join(UserRepository, UserRepository.repository_id == Repository.id)
        .where(Repository.id == repo_id, UserRepository.user_id == user.id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "repository not found")
    return row[0], row[1]


@router.get("/repos/{repo_id}/settings")
def read_settings(repo_id: int, user: SignedIn, factory: SessionFactory) -> SettingsBody:
    with session_scope(factory) as session:
        repo, _ = _own(session, user, repo_id)
        return SettingsBody(enabled=repo.enabled, settings=repo.settings)


@router.put("/repos/{repo_id}/settings")
def update_settings(
    repo_id: int, body: SettingsBody, user: SignedIn, factory: SessionFactory
) -> SettingsBody:
    """Save the switch and settings; the next review uses them (a key in .redline.yml wins)."""
    if len(json.dumps(body.settings)) > MAX_CONFIG_BYTES:
        raise HTTPException(422, ["the settings are larger than 64 KB"])
    _, problems = validate(body.settings)
    if problems:
        raise HTTPException(422, problems)
    with session_scope(factory) as session:
        repo, admin = _own(session, user, repo_id)
        if not admin:
            raise HTTPException(403, "only repository admins can change Redline's settings")
        repo.enabled, repo.settings = body.enabled, body.settings
        return SettingsBody(enabled=repo.enabled, settings=repo.settings)
