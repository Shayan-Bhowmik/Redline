from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_scope
from redline.models import Delivery, Job

RETENTION = timedelta(days=7)


def record_delivery(
    factory: sessionmaker[Session],
    delivery_id: str,
    event: str,
    job: tuple[str, dict[str, Any]] | None = None,
) -> bool:
    """Store a delivery ID and, if given, its (kind, payload) job in the same transaction.

    Returns False if the delivery was already stored (a replay); then no job is added either.
    """
    try:
        with session_scope(factory) as session:
            now = _now()
            session.add(Delivery(delivery_id=delivery_id, event=event, received_at=now))
            if job:
                session.add(Job(kind=job[0], payload=job[1], run_after=now, created_at=now))
    except IntegrityError:
        # Insert-and-catch, not select-then-insert: two concurrent replays cannot both win.
        return False
    return True


def delete_old_deliveries(factory: sessionmaker[Session], now: datetime | None = None) -> int:
    """Delete deliveries older than RETENTION. Returns the number removed."""
    cutoff = (now or _now()) - RETENTION
    with session_scope(factory) as session:
        result = session.execute(delete(Delivery).where(Delivery.received_at < cutoff))
        return int(result.rowcount)  # type: ignore[attr-defined]


def _now() -> datetime:
    return datetime.now(UTC)
