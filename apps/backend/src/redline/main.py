import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request, Response
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from redline.db import session_factory
from redline.deliveries import delete_old_deliveries, record_delivery
from redline.signature import is_valid_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("redline.webhook")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # shortcut: cleanup runs only at startup (Render restarts after every sleep); P1-09's worker
    # can run it periodically if the service ever stays up for days.
    try:
        removed = await run_in_threadpool(delete_old_deliveries, session_factory())
        logger.info("deleted %d deliveries older than 7 days", removed)
    except Exception:
        # A cleanup failure must not stop the service from receiving webhooks.
        logger.exception("delivery cleanup failed")
    yield


app = FastAPI(title="Redline", lifespan=lifespan)

SessionFactory = Annotated[sessionmaker[Session], Depends(session_factory)]


@app.post("/webhook", status_code=202)
async def webhook(
    request: Request,
    factory: SessionFactory,
    x_github_delivery: Annotated[str | None, Header()] = None,
    x_github_event: Annotated[str | None, Header()] = None,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> Response:
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
    if not secret:
        logger.error("GITHUB_WEBHOOK_SECRET is not set; rejecting delivery=%s", x_github_delivery)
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

    event = (x_github_event or "")[:64]
    if not await run_in_threadpool(record_delivery, factory, x_github_delivery, event):
        logger.info("webhook duplicate ignored delivery=%s event=%s", x_github_delivery, event)
        return Response(status_code=200)

    logger.info("webhook received delivery=%s event=%s", x_github_delivery, event)
    return Response(status_code=202)
