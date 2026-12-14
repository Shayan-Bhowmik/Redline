import logging
import os
from typing import Annotated

from fastapi import FastAPI, Header, Request, Response

from redline.signature import is_valid_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("redline.webhook")

app = FastAPI(title="Redline")


@app.post("/webhook", status_code=202)
async def webhook(
    request: Request,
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

    logger.info("webhook received delivery=%s event=%s", x_github_delivery, x_github_event)
    return Response(status_code=202)
