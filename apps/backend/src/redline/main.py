import logging
from typing import Annotated

from fastapi import FastAPI, Header, Response

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("redline.webhook")

app = FastAPI(title="Redline")


@app.post("/webhook", status_code=202)
async def webhook(
    x_github_delivery: Annotated[str | None, Header()] = None,
    x_github_event: Annotated[str | None, Header()] = None,
) -> Response:
    # The body is deliberately not read: it is untrusted until signature verification (P1-03).
    logger.info("webhook received delivery=%s event=%s", x_github_delivery, x_github_event)
    return Response(status_code=202)
