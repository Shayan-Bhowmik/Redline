from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from redline.db import Base
from redline.rules import Severity

JOB_STATUSES = ("pending", "running", "done", "dead")
INSTALLATION_STATUSES = ("active", "suspended", "deleted")
REVIEW_STATUSES = ("pending", "posted", "failed")


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class Delivery(Base):
    """One row per webhook delivery GitHub sent us; the primary key makes repeats impossible."""

    __tablename__ = "deliveries"

    delivery_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Job(Base):
    """A unit of background work. The worker claims pending jobs whose run_after has passed."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(_one_of("status", JOB_STATUSES), name="status"),
        # The worker's claim query: pending jobs, oldest run_after first.
        Index("ix_jobs_status_run_after", "status", "run_after"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class User(Base):
    """A dashboard user, known by their GitHub account."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    github_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    login: Mapped[str] = mapped_column(String(100))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Installation(Base):
    """One installation of the GitHub App on a user or organization account."""

    __tablename__ = "installations"
    __table_args__ = (CheckConstraint(_one_of("status", INSTALLATION_STATUSES), name="status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    github_installation_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    account_login: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UserInstallation(Base):
    """Which installations a user may see: the tenant boundary for every dashboard query."""

    __tablename__ = "user_installations"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Indexed on its own: the primary key's index starts with user_id.
    installation_id: Mapped[int] = mapped_column(
        ForeignKey("installations.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    github_repo_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    installation_id: Mapped[int] = mapped_column(
        ForeignKey("installations.id", ondelete="CASCADE"), index=True
    )
    full_name: Mapped[str] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Review(Base):
    """One review of a pull request's head commit. Webhook reviews are run 1; a rerun on the
    same commit adds a row with the next run number."""

    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("repository_id", "pr_number", "head_sha", "run"),
        CheckConstraint(_one_of("status", REVIEW_STATUSES), name="status"),
        # Review history per repository, newest first, with (created_at, id) as the cursor.
        Index("ix_reviews_repository_id_created_at", "repository_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    pr_number: Mapped[int] = mapped_column(Integer)
    head_sha: Mapped[str] = mapped_column(String(40))
    run: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    counts: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)  # findings by severity
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    github_review_id: Mapped[int | None] = mapped_column(BigInteger)
    # The summary body posted to GitHub (P5-07); messages in it are already redacted. None for
    # reviews stored before it was kept, and for pending or failed ones.
    summary: Mapped[str | None] = mapped_column(Text)
    # Indexed for the retention cleanup, which deletes by age across all repositories.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = (CheckConstraint(_one_of("severity", tuple(Severity)), name="severity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_id: Mapped[int] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"), index=True)
    file: Mapped[str] = mapped_column(Text)
    line: Mapped[int | None] = mapped_column(Integer)
    rule_id: Mapped[str] = mapped_column(String(16))
    severity: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)  # redacted before it is stored
    suggestion: Mapped[str | None] = mapped_column(Text)
    # Indexed so deleting a review (retention) finds the findings pointing at it quickly.
    resolved_in_review_id: Mapped[int | None] = mapped_column(
        ForeignKey("reviews.id", ondelete="SET NULL"), index=True
    )


class UsageDaily(Base):
    """Daily counters per installation for the analytics charts."""

    __tablename__ = "usage_daily"

    installation_id: Mapped[int] = mapped_column(
        ForeignKey("installations.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    review_count: Mapped[int] = mapped_column(Integer, default=0)
    findings_by_severity: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)


class LoginCode(Base):
    """A single-use code that hands a finished GitHub sign-in to the dashboard (ADR-004).
    Only its SHA-256 is stored, so a leaked database row cannot be redeemed."""

    __tablename__ = "login_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class UserRepository(Base):
    """Which repositories a user may see, and whether they may change Redline's settings there
    (GitHub repository admins only). Refreshed from GitHub at every sign-in."""

    __tablename__ = "user_repositories"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    can_admin: Mapped[bool] = mapped_column(Boolean, default=False)
