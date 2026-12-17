"""Redelivery of webhooks that failed while the service slept (P6-08). GitHub is mocked."""

import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
import respx
from sqlalchemy.orm import Session, sessionmaker
from test_webhook import BODY, DELIVERY, SECRET, jobs, post, sign

from redline import redeliver
from redline.deliveries import record_delivery
from redline.github_app import API_URL, GitHubApp, make_http
from redline.redeliver import redeliver_failed, to_redeliver

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
SINCE = NOW - redeliver.WINDOW
LIST_URL = f"{API_URL}/app/hook/deliveries"


def delivery(
    id_: int, guid: str, status: str = "Invalid HTTP Response: 503", ago_min: int = 5
) -> dict[str, Any]:
    at = (NOW - timedelta(minutes=ago_min)).isoformat().replace("+00:00", "Z")
    code = 200 if status == "OK" else 0
    return {
        "id": id_,
        "guid": guid,
        "delivered_at": at,
        "status": status,
        "status_code": code,
        "redelivery": False,
        "event": "pull_request",
        "action": "opened",
    }


def test_failed_delivery_is_redelivered_once() -> None:
    assert to_redeliver([delivery(1, "g1")], set(), SINCE) == [1]


def test_newest_attempt_is_the_one_redelivered() -> None:
    attempts = [delivery(9, "g1", ago_min=1), delivery(1, "g1", ago_min=20)]
    assert to_redeliver(attempts, set(), SINCE) == [9]


@pytest.mark.parametrize(
    ("deliveries", "received"),
    [
        ([delivery(2, "g1", status="OK", ago_min=1), delivery(1, "g1")], set()),  # a retry worked
        ([delivery(1, "g1")], {"g1"}),  # GitHub timed out, but the service did get it
        ([delivery(i, "g1") for i in range(redeliver.MAX_ATTEMPTS)], set()),  # keeps failing
        ([delivery(1, "g1", ago_min=25 * 60)], set()),  # older than the window
    ],
)
def test_deliveries_left_alone(deliveries: list[dict[str, Any]], received: set[str]) -> None:
    assert to_redeliver(deliveries, received, SINCE) == []


@pytest.fixture
def github(private_key: str) -> Iterator[tuple[GitHubApp, respx.MockRouter]]:
    """Every route must be mocked and called; with no token route, an installation token
    request would fail the test: these endpoints take the app's JWT only."""
    with respx.mock(assert_all_mocked=True) as router, make_http() as http:
        yield GitHubApp("Iv23liTEST", private_key, http), router


def test_pass_pages_redelivers_and_skips_stored(
    github: tuple[GitHubApp, respx.MockRouter], migrated_factory: sessionmaker[Session]
) -> None:
    app, router = github
    record_delivery(migrated_factory, "g-received", "pull_request")
    next_page = f"{LIST_URL}?per_page=100&cursor=v1_abc"
    listing = router.get(LIST_URL).mock(
        side_effect=[
            httpx.Response(
                200,
                json=[delivery(30, "g-new"), delivery(20, "g-received", ago_min=6)],
                headers={"Link": f'<{next_page}>; rel="next"'},
            ),
            # The second page reaches past the window, so no third page is asked for.
            httpx.Response(
                200,
                json=[
                    delivery(10, "g-old-ok", status="OK", ago_min=30),
                    delivery(5, "g-ancient", ago_min=30 * 60),
                ],
                headers={"Link": f'<{LIST_URL}?cursor=v1_more>; rel="next"'},
            ),
        ]
    )
    attempts = router.post(f"{LIST_URL}/30/attempts").mock(
        return_value=httpx.Response(202, json={})
    )

    assert redeliver_failed(app, app._http, migrated_factory, NOW) == 1
    assert listing.call_count == 2
    assert listing.calls[1].request.url.params["cursor"] == "v1_abc"
    assert attempts.call_count == 1
    # Both calls authenticate as the app with a JWT, not an installation token.
    bearer = attempts.calls[0].request.headers["Authorization"].removeprefix("Bearer ")
    assert jwt.decode(bearer, options={"verify_signature": False})["iss"] == "Iv23liTEST"


def test_one_refused_redelivery_does_not_block_the_rest(
    github: tuple[GitHubApp, respx.MockRouter], migrated_factory: sessionmaker[Session]
) -> None:
    app, router = github
    router.get(LIST_URL).mock(
        return_value=httpx.Response(200, json=[delivery(2, "g2", ago_min=1), delivery(1, "g1")])
    )
    refused = router.post(f"{LIST_URL}/2/attempts").mock(return_value=httpx.Response(422))
    sent = router.post(f"{LIST_URL}/1/attempts").mock(return_value=httpx.Response(202, json={}))
    assert redeliver_failed(app, app._http, migrated_factory, NOW) == 1
    assert refused.called and sent.called


def test_loop_survives_errors_and_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(redeliver, "FIRST_RUN_SECONDS", 0.0)
    monkeypatch.setattr(redeliver, "INTERVAL_SECONDS", 0.0)
    stop = threading.Event()
    calls: list[int] = []

    def flaky(*_: object) -> int:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("GitHub unreachable")
        stop.set()
        return 0

    monkeypatch.setattr(redeliver, "redeliver_failed", flaky)
    thread = threading.Thread(
        target=redeliver.run_forever, args=(object(), object(), lambda: None, stop)
    )
    thread.start()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert len(calls) == 2  # the first failure did not end the loop


def test_delivery_missed_while_asleep_is_reviewed_once(
    github: tuple[GitHubApp, respx.MockRouter],
    migrated_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub recorded a failure (the service was asleep). The pass asks for a redelivery,
    GitHub sends the same GUID again, a review job is queued, and later passes leave it."""
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("GITHUB_APP_SLUG", "redline-gate-dev")
    app, router = github
    router.get(LIST_URL).mock(return_value=httpx.Response(200, json=[delivery(7, DELIVERY)]))

    def github_resends(_: httpx.Request) -> httpx.Response:
        assert post(BODY, sign(BODY), delivery=DELIVERY) == 202
        return httpx.Response(202, json={})

    attempts = router.post(f"{LIST_URL}/7/attempts").mock(side_effect=github_resends)

    assert redeliver_failed(app, app._http, migrated_factory, NOW) == 1
    assert [job.kind for job in jobs(migrated_factory)] == ["review"]
    # GitHub still lists the old failure, but the GUID is now stored: nothing more is sent.
    assert redeliver_failed(app, app._http, migrated_factory, NOW) == 0
    assert attempts.call_count == 1
    assert len(jobs(migrated_factory)) == 1
