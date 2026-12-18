import json
import logging
import os
import re
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from redline import api, auth, redeliver, settings
from redline.db import session_factory
from redline.deliveries import delete_old_deliveries, record_delivery
from redline.events import bot_login, review_job, skip_reason
from redline.github_app import GitHubApp, make_http
from redline.jobs import MAX_REVIEWS_PER_DAY, reviews_today
from redline.signature import is_valid_signature
from redline.store import delete_old_reviews
from redline.worker import run_forever

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("redline.webhook")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings.check()  # stop here, before any work, if a setting is missing or malformed
    # shortcut: cleanup runs only at startup (Render restarts after every sleep); P1-09's worker
    # can run it periodically if the service ever stays up for days.
    try:
        removed = await run_in_threadpool(delete_old_deliveries, session_factory())
        logger.info("deleted %d deliveries older than 7 days", removed)
    except Exception:
        # A cleanup failure must not stop the service from receiving webhooks.
        logger.exception("delivery cleanup failed")
    try:
        removed = await run_in_threadpool(delete_old_reviews, session_factory())
        logger.info("deleted %d reviews past the retention window", removed)
    except Exception:
        logger.exception("review cleanup failed")
    # Daemon thread: pending and stuck jobs are picked up again after every restart.
    stop = threading.Event()
    worker = threading.Thread(
        target=run_forever, args=(session_factory, stop), name="redline-worker", daemon=True
    )
    worker.start()
    # Webhooks that failed while the service slept are asked for again (P6-08).
    http = make_http()
    redeliverer = threading.Thread(
        target=redeliver.run_forever,
        args=(GitHubApp.from_env(http), http, session_factory, stop),
        name="redline-redeliver",
        daemon=True,
    )
    redeliverer.start()
    yield
    stop.set()
    worker.join(timeout=30)
    redeliverer.join(timeout=15)
    http.close()


def allowed_origins() -> list[str]:
    """The dashboard origins from CORS_ALLOWED_ORIGINS (comma-separated). Unset allows none,
    and a wildcard is never honored: only listed origins may call the API from a browser."""
    origins = [o.strip().rstrip("/") for o in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")]
    return [o for o in origins if o and o != "*"]


def preview_origin_regex() -> str | None:
    """Vercel preview deployments of the dashboard: only the per-commit URLs of one project in
    one account, `https://<project>-<9 letters/digits>-<scope>.vercel.app` (P6-06). Branch URLs
    (`<project>-git-<branch>-<scope>`) are left out: another account whose scope ends in
    `-<scope>` could produce a matching one, while the random 9-character part cannot be
    chosen. Unset (both CORS_PREVIEW_VERCEL_* empty) allows no preview."""
    project = os.environ.get("CORS_PREVIEW_VERCEL_PROJECT", "").strip()
    scope = os.environ.get("CORS_PREVIEW_VERCEL_SCOPE", "").strip()
    if not (project and scope):
        return None
    return rf"https://{re.escape(project)}-[a-z0-9]{{9}}-{re.escape(scope)}\.vercel\.app"


app = FastAPI(title="Redline", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),  # read at startup, like the rest of the server settings
    allow_origin_regex=preview_origin_regex(),  # Starlette matches the whole origin
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Retry-After"],
    allow_credentials=False,  # the API takes a bearer token, never cookies, across origins
)
app.include_router(auth.router)
app.include_router(api.router)

SessionFactory = Annotated[sessionmaker[Session], Depends(session_factory)]


@app.get("/health", include_in_schema=False)
def health() -> dict[str, str]:
    """Liveness for the container and the host: answers without touching the database, so a
    database outage does not get the service restarted (that check is /health/db, P6-09).
    `commit` is the deployed commit (Render sets RENDER_GIT_COMMIT), so the deploy job (P7-04)
    can confirm the approved commit is the one running; the repository is public anyway."""
    return {"status": "ok", "commit": os.environ.get("RENDER_GIT_COMMIT", "unknown")}


@app.get("/health/db", include_in_schema=False)
def health_db(factory: SessionFactory) -> JSONResponse:
    """One trivial query, for the daily keep-alive (P6-09): a request to the sleeping service
    wakes it, and the query (plus the worker's polling while awake) is database activity, so
    Supabase does not pause the free project."""
    try:
        with factory() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:
        # Only the error type: driver messages can name the host and the user.
        logger.error("database health check failed: %s", type(exc).__name__)
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})


@app.post("/webhook", status_code=202)
async def webhook(
    request: Request,
    factory: SessionFactory,
    x_github_delivery: Annotated[str | None, Header()] = None,
    x_github_event: Annotated[str | None, Header()] = None,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> Response:
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
    app_slug = os.environ.get("GITHUB_APP_SLUG", "")
    if not secret or not app_slug:
        # Fail closed: without the secret we cannot verify, without the slug no loop guard.
        logger.error("webhook secret or app slug not set; delivery=%s", x_github_delivery)
        return Response(status_code=500)

    # Raw bytes only; nothing may parse the body before the signature is checked.
    body = await request.body()
    if not is_valid_signature(secret, body, x_hub_signature_256):
        logger.warning("webhook rejected: bad signature delivery=%s", x_github_delivery)
        return Response(status_code=401)

    # Only signed requests reach here, so nobody can pre-claim delivery IDs.
    if not x_github_delivery or len(x_github_delivery) > 64:
        logger.warning("webhook rejected: missing or oversized delivery ID")
        return Response(status_code=400)

    # The signature passed, so the body really came from GitHub and may now be parsed.
    try:
        payload = json.loads(body)
    except ValueError:
        logger.warning("webhook rejected: body is not JSON delivery=%s", x_github_delivery)
        return Response(status_code=400)

    event = (x_github_event or "")[:64]
    reason = skip_reason(event, payload, bot_login(app_slug))
    job = None
    if not reason:
        job = review_job(payload)
        if job:
            job["delivery_id"] = x_github_delivery  # failures are logged with it
        reason = None if job else "pull request payload lacks review fields"
    if (
        job
        and await run_in_threadpool(reviews_today, factory, job["repo"], datetime.now(UTC))
        >= MAX_REVIEWS_PER_DAY
    ):
        # shortcut: two deliveries at the same moment can both pass the check (one review over).
        reason = f"daily review cap ({MAX_REVIEWS_PER_DAY}) reached repo={job['repo']}"
        job = None

    # One transaction: a replayed delivery can never add a second job.
    recorded = await run_in_threadpool(
        record_delivery, factory, x_github_delivery, event, ("review", job) if job else None
    )
    if not recorded:
        logger.info("webhook duplicate ignored delivery=%s event=%s", x_github_delivery, event)
        return Response(status_code=200)
    if reason:
        logger.info("webhook ignored delivery=%s reason=%s", x_github_delivery, reason)
        return Response(status_code=200)

    # Only enqueued: the worker fetches and analyzes, so GitHub gets its answer at once.
    logger.info("webhook accepted for review delivery=%s event=%s", x_github_delivery, event)
    return Response(status_code=202)
