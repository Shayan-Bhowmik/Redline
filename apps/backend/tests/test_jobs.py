import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, sessionmaker

from redline.db import make_engine, session_scope
from redline.jobs import LOCK_TIMEOUT, MAX_ATTEMPTS, claim_job, next_due_job
from redline.main import app
from redline.models import Job
from redline.worker import HANDLERS, run_forever, run_once

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
PAYLOAD = {
    "installation_id": 42,
    "repo": "o/r",
    "pr_number": 7,
    "head_sha": "abc",
    "delivery_id": "d-9",
}


class FakeClock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def add_job(factory: sessionmaker[Session], **values: Any) -> int:
    fields: dict[str, Any] = {
        "kind": "review",
        "payload": PAYLOAD,
        "run_after": NOW,
        "created_at": NOW,
    } | values
    with session_scope(factory) as session:
        job = Job(**fields)
        session.add(job)
        session.flush()
        return job.id


def load(factory: sessionmaker[Session], job_id: int) -> Job:
    with session_scope(factory) as session:
        job = session.get(Job, job_id)
        assert job is not None
        return job


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    monkeypatch.setitem(HANDLERS, "review", calls.append)
    return calls


def failing(_: dict[str, Any]) -> None:
    raise RuntimeError("GitHub said 502")


def test_claim_marks_running_and_counts_attempt(migrated_factory: sessionmaker[Session]) -> None:
    job_id = add_job(migrated_factory)
    job = claim_job(migrated_factory, NOW)
    assert job is not None
    assert (job.id, job.status, job.attempts, job.payload) == (job_id, "running", 1, PAYLOAD)
    assert job.locked_at is not None
    assert claim_job(migrated_factory, NOW) is None  # nothing else is pending


def test_claim_takes_oldest_due_job_and_skips_future_ones(
    migrated_factory: sessionmaker[Session],
) -> None:
    later = add_job(migrated_factory, run_after=NOW + timedelta(minutes=1))
    older = add_job(migrated_factory, run_after=NOW - timedelta(minutes=5))
    newer = add_job(migrated_factory, run_after=NOW - timedelta(minutes=1))
    claimed = [claim_job(migrated_factory, NOW) for _ in range(3)]
    assert [j.id if j else None for j in claimed] == [older, newer, None]
    assert load(migrated_factory, later).status == "pending"


def test_postgres_claim_uses_skip_locked() -> None:
    sql = str(next_due_job(NOW).compile(dialect=postgresql.dialect()))  # type: ignore[no-untyped-call]
    assert sql.endswith("FOR UPDATE SKIP LOCKED")


def test_concurrent_workers_never_claim_the_same_job(
    migrated_factory: sessionmaker[Session],
) -> None:
    add_job(migrated_factory)
    start = threading.Barrier(8)
    won: list[Job | None] = []

    def worker() -> None:
        start.wait()
        won.append(claim_job(migrated_factory, NOW))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(1 for j in won if j is not None) == 1


def test_successful_job_is_done(
    migrated_factory: sessionmaker[Session], ran: list[dict[str, Any]]
) -> None:
    job_id = add_job(migrated_factory)
    assert run_once(migrated_factory, FakeClock()) is True
    assert ran == [PAYLOAD]
    job = load(migrated_factory, job_id)
    assert (job.status, job.attempts, job.locked_at, job.last_error) == ("done", 1, None, None)
    assert run_once(migrated_factory, FakeClock()) is False  # queue empty


def test_failing_job_retried_with_backoff_then_dead(
    migrated_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setitem(HANDLERS, "review", failing)
    clock = FakeClock()
    job_id = add_job(migrated_factory)
    waits = [timedelta(seconds=s) for s in (30, 60, 120, 240)]
    for attempt, wait in enumerate(waits, start=1):
        assert run_once(migrated_factory, clock) is True
        job = load(migrated_factory, job_id)
        assert (job.status, job.attempts) == ("pending", attempt)
        assert job.last_error == "RuntimeError: GitHub said 502"
        retry_at = clock.now + wait
        clock.now = retry_at - timedelta(seconds=1)
        assert run_once(migrated_factory, clock) is False  # not due yet: backoff holds
        clock.now = retry_at
    assert run_once(migrated_factory, clock) is True  # attempt 5 of 5
    job = load(migrated_factory, job_id)
    assert (job.status, job.attempts, job.locked_at) == ("dead", MAX_ATTEMPTS, None)
    assert f"job {job_id} review dead after 5 attempts delivery=d-9" in caplog.text
    assert "RuntimeError delivery=d-9" in caplog.text  # each failed attempt too
    clock.now += timedelta(days=1)
    assert run_once(migrated_factory, clock) is False  # dead jobs are kept, never retried


def test_stuck_running_job_recovered_fresh_one_left_alone(
    migrated_factory: sessionmaker[Session], ran: list[dict[str, Any]]
) -> None:
    stuck = add_job(
        migrated_factory,
        status="running",
        attempts=1,
        locked_at=NOW - LOCK_TIMEOUT - timedelta(seconds=1),
    )
    busy = add_job(migrated_factory, status="running", attempts=1, locked_at=NOW - LOCK_TIMEOUT)
    assert run_once(migrated_factory, FakeClock()) is True
    assert ran == [PAYLOAD]
    stuck_job = load(migrated_factory, stuck)
    assert (stuck_job.status, stuck_job.attempts) == ("done", 2)  # the lost run still counts
    assert load(migrated_factory, busy).status == "running"  # its worker may still be on it


def test_restart_resumes_pending_and_stuck_jobs(
    migrated_factory: sessionmaker[Session],
    ran: list[dict[str, Any]],
    valid_settings: dict[str, str],
) -> None:
    real_now = datetime.now(UTC)
    pending = add_job(migrated_factory, run_after=real_now)
    stuck = add_job(
        migrated_factory, status="running", attempts=1, locked_at=real_now - timedelta(hours=1)
    )
    with TestClient(app):  # startup launches the worker thread
        deadline = time.monotonic() + 10
        while len(ran) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
    assert [load(migrated_factory, j).status for j in (pending, stuck)] == ["done", "done"]


def test_worker_loop_survives_database_errors(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    unmigrated = sessionmaker(make_engine(f"sqlite:///{tmp_path / 'empty.db'}"))

    class OneRound(threading.Event):
        def wait(self, timeout: float | None = None) -> bool:
            self.set()  # stop after the first pause
            return True

    run_forever(lambda: unmigrated, OneRound())
    assert "worker loop error" in caplog.text


def test_job_status_must_be_known(migrated_factory: sessionmaker[Session]) -> None:
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        add_job(migrated_factory, status="paused")
    with session_scope(migrated_factory) as session:
        assert list(session.scalars(select(Job))) == []
