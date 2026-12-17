"""Redeliver webhooks that failed while the service slept (P6-08, FR-30).

GitHub gives a delivery 10 seconds and never retries it, and the free Render service takes
longer than that to wake. So shortly after startup, and every few minutes while awake, this
lists the app's recent deliveries and asks GitHub to send the failed ones again. A redelivery
keeps its X-GitHub-Delivery GUID, so the webhook's replay check still stops any double review.
"""

import logging
import threading
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from redline.github_app import GitHubApp
from redline.models import Delivery

logger = logging.getLogger("redline.redeliver")

# Long enough to cover a sleep-and-wake; GitHub itself only allows redelivery within 3 days.
WINDOW = timedelta(hours=24)
MAX_ATTEMPTS = 3  # per GUID, counting the original: a delivery that keeps failing is left alone
FIRST_RUN_SECONDS = 30.0  # lets the request that woke the service finish and be recorded first
INTERVAL_SECONDS = 300.0


def to_redeliver(
    deliveries: Iterable[dict[str, Any]], received: set[str], since: datetime
) -> list[int]:
    """The delivery IDs to redeliver: one per GUID that has no successful attempt, that this
    service never stored, and that has had fewer than MAX_ATTEMPTS attempts. Newest first."""
    by_guid: dict[str, list[dict[str, Any]]] = {}
    for d in deliveries:
        if datetime.fromisoformat(d["delivered_at"]) >= since:
            by_guid.setdefault(d["guid"], []).append(d)
    return [
        attempts[0]["id"]
        for guid, attempts in by_guid.items()
        if guid not in received
        and len(attempts) < MAX_ATTEMPTS
        and not any(a["status"] == "OK" for a in attempts)
    ]


def recent_deliveries(http: httpx.Client, app_jwt: str, since: datetime) -> list[dict[str, Any]]:
    """The app's webhook deliveries since `since`, newest first, following the cursor pages."""
    found: list[dict[str, Any]] = []
    url: str | None = "/app/hook/deliveries"
    params: dict[str, int] | None = {"per_page": 100}
    while url:
        response = http.get(url, params=params, headers={"Authorization": f"Bearer {app_jwt}"})
        response.raise_for_status()
        page: list[dict[str, Any]] = response.json()
        found.extend(page)
        if not page or datetime.fromisoformat(page[-1]["delivered_at"]) < since:
            break  # the rest is older than the window
        url = response.links.get("next", {}).get("url")
        params = None  # the "next" URL already carries the cursor
    return found


def stored_guids(factory: sessionmaker[Session], guids: set[str]) -> set[str]:
    """The GUIDs among `guids` that the webhook already stored (received and verified)."""
    if not guids:
        return set()
    with factory() as session:
        rows = session.scalars(select(Delivery.delivery_id).where(Delivery.delivery_id.in_(guids)))
        return set(rows)


def redeliver_failed(
    app: GitHubApp, http: httpx.Client, factory: sessionmaker[Session], now: datetime
) -> int:
    """One pass: redeliver every failed delivery in the window. Returns how many were asked."""
    since = now - WINDOW
    app_jwt = app.app_jwt()
    deliveries = recent_deliveries(http, app_jwt, since)
    received = stored_guids(factory, {d["guid"] for d in deliveries})
    ids = to_redeliver(deliveries, received, since)
    asked = 0
    for delivery_id in ids:
        response = http.post(
            f"/app/hook/deliveries/{delivery_id}/attempts",
            headers={"Authorization": f"Bearer {app_jwt}"},
        )
        if response.is_success:
            asked += 1
            logger.info("asked GitHub to redeliver delivery id=%d", delivery_id)
        else:  # one refused redelivery must not block the others
            logger.warning("redelivery refused id=%d status=%d", delivery_id, response.status_code)
    return asked


def run_forever(
    app: GitHubApp,
    http: httpx.Client,
    factory: Callable[[], sessionmaker[Session]],
    stop: threading.Event,
) -> None:
    """The redelivery loop: a first pass soon after startup, then one every INTERVAL_SECONDS."""
    wait = FIRST_RUN_SECONDS
    while not stop.wait(wait):
        wait = INTERVAL_SECONDS
        try:
            asked = redeliver_failed(app, http, factory(), datetime.now(UTC))
            if asked:
                logger.info("redelivery pass: %d failed deliveries sent again", asked)
        except Exception:
            # GitHub or the database may be down; the next pass tries again.
            logger.exception("redelivery pass failed")
