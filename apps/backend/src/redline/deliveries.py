from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_scope
from redline.models import Delivery

RETENTION = timedelta(days=7)


def record_delivery(factory: sessionmaker[Session], delivery_id: str, event: str) -> bool:
    """Store a delivery ID. Returns False if it was already stored (a replay)."""
    try:
        with session_scope(factory) as session:
            session.add(Delivery(delivery_id=delivery_id, event=event, received_at=_now()))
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
