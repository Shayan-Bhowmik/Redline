from datetime import datetime, timedelta

from sqlalchemy import Select, select, update
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_scope
from redline.models import Job

MAX_ATTEMPTS = 5
BACKOFF_BASE = timedelta(seconds=30)  # waits 30 s, 1 min, 2 min, 4 min between attempts
# A running job not finished after this long belongs to a worker that died (crash, restart).
LOCK_TIMEOUT = timedelta(minutes=10)
ERROR_LIMIT = 2000
MAX_REVIEWS_PER_DAY = 30  # per repository (FR-17); more deliveries that day are not reviewed


def reviews_today(factory: sessionmaker[Session], repo: str, now: datetime) -> int:
    """Review jobs queued for this repository in the 24 hours before `now`."""
    since = now - timedelta(days=1)
    with session_scope(factory) as session:
        payloads = session.scalars(
            select(Job.payload).where(Job.kind == "review", Job.created_at >= since)
        )
        # shortcut: filters the JSON payload in Python, fine for a private app's few dozen jobs a
        # day; add an indexed repo column if many busy repositories install it.
        return sum(1 for payload in payloads if payload.get("repo") == repo)


def next_due_job(now: datetime) -> Select[int]:
    """The oldest due pending job's ID, locked for this transaction."""
    return (
        select(Job.id)
        .where(Job.status == "pending", Job.run_after <= now)
        .order_by(Job.run_after, Job.id)
        .limit(1)
        # Postgres: concurrent workers skip rows another worker holds. SQLite ignores this,
        # so the guarded UPDATE in claim_job is the lock there.
        .with_for_update(skip_locked=True)
    )


def claim_job(factory: sessionmaker[Session], now: datetime) -> Job | None:
    """Take the oldest due pending job, mark it running and count the attempt."""
    with session_scope(factory) as session:
        job_id = session.scalar(next_due_job(now))
        if job_id is None:
            return None
        claimed = session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "pending")
            .values(status="running", locked_at=now, attempts=Job.attempts + 1)
        )
        if claimed.rowcount != 1:  # type: ignore[attr-defined]
            return None  # another worker claimed it between our SELECT and UPDATE
        return session.get(Job, job_id, populate_existing=True)


def finish_job(factory: sessionmaker[Session], job_id: int) -> None:
    with session_scope(factory) as session:
        session.execute(update(Job).where(Job.id == job_id).values(status="done", locked_at=None))


def fail_job(
    factory: sessionmaker[Session], job: Job, error: str, now: datetime
) -> datetime | None:
    """Schedule a retry with exponential backoff, or mark the job dead.

    Returns the retry time, or None if the job is now dead.
    """
    dead = job.attempts >= MAX_ATTEMPTS
    retry_at = None if dead else now + BACKOFF_BASE * 2 ** (job.attempts - 1)
    values = (
        {"status": "dead"} if retry_at is None else {"status": "pending", "run_after": retry_at}
    )
    with session_scope(factory) as session:
        session.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(locked_at=None, last_error=error[:ERROR_LIMIT], **values)
        )
    return retry_at


def recover_stuck_jobs(factory: sessionmaker[Session], now: datetime) -> int:
    """Put running jobs whose worker died back to pending. Returns how many."""
    with session_scope(factory) as session:
        result = session.execute(
            update(Job)
            .where(Job.status == "running", Job.locked_at < now - LOCK_TIMEOUT)
            .values(status="pending", locked_at=None, run_after=now)
        )
        return int(result.rowcount)  # type: ignore[attr-defined]
