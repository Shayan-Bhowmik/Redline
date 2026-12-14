from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from redline.db import session_scope
from redline.deliveries import delete_old_deliveries, record_delivery
from redline.models import Delivery

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def ids(factory: sessionmaker[Session]) -> list[str]:
    with session_scope(factory) as session:
        return sorted(session.scalars(select(Delivery.delivery_id)))


def test_first_delivery_recorded_repeat_refused(migrated_factory: sessionmaker[Session]) -> None:
    assert record_delivery(migrated_factory, "d-1", "pull_request") is True
    assert record_delivery(migrated_factory, "d-1", "pull_request") is False
    assert ids(migrated_factory) == ["d-1"]


def test_cleanup_removes_only_rows_older_than_seven_days(
    migrated_factory: sessionmaker[Session],
) -> None:
    ages = {"old": timedelta(days=8), "edge": timedelta(days=7), "new": timedelta(days=1)}
    with session_scope(migrated_factory) as session:
        for name, age in ages.items():
            session.add(Delivery(delivery_id=name, event="pull_request", received_at=NOW - age))

    assert delete_old_deliveries(migrated_factory, now=NOW) == 1
    assert ids(migrated_factory) == ["edge", "new"]
    assert delete_old_deliveries(migrated_factory, now=NOW) == 0
