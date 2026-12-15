import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cache
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from redline.comments import place_comments, post_review
from redline.config import fetch_config
from redline.github_app import GitHubApp, make_http
from redline.jobs import claim_job, fail_job, finish_job, recover_stuck_jobs
from redline.pr_files import fetch_contents, fetch_pr_files
from redline.review import analyze_pull_request

logger = logging.getLogger("redline.worker")

POLL_SECONDS = 2.0

Handler = Callable[[dict[str, Any]], None]


@cache
def github() -> GitHubApp:
    # One app per process so installation tokens stay cached between jobs.
    return GitHubApp.from_env(make_http())


def review(payload: dict[str, Any]) -> None:
    app, installation, repo = github(), payload["installation_id"], payload["repo"]
    files = fetch_pr_files(app, installation, repo, payload["pr_number"])
    contents = fetch_contents(app, installation, repo, payload["head_sha"], files)
    without_patch = sum(1 for f in files if f.patch is None)
    logger.info(
        "review fetched %d files (%d without patch, %d full texts) repo=%s pr=%d sha=%s",
        len(files),
        without_patch,
        len(contents),
        payload["repo"],
        payload["pr_number"],
        payload["head_sha"],
    )
    # Jobs queued before base_sha existed read the default branch.
    config = fetch_config(app, installation, repo, payload.get("base_sha"))
    if config.problems:
        logger.warning("invalid %s, using defaults: %s", config.source, "; ".join(config.problems))
    result = analyze_pull_request(files, contents, config)
    inline, unplaced = place_comments(result.findings, result.diffs)
    logger.info(
        "review found %d findings (%d inline, %d for the summary, %d skipped files) "
        "config=%s preset=%s min_severity=%s",
        len(result.findings),
        len(inline),
        len(unplaced),
        len(result.skipped),
        config.source,
        config.config.preset,
        config.config.severity,
    )
    post_review(app, payload, result, inline, unplaced)
    logger.info(
        "review posted delivery=%s repo=%s pr=%d sha=%s",
        payload.get("delivery_id"),
        repo,
        payload["pr_number"],
        payload["head_sha"],
    )


HANDLERS: dict[str, Handler] = {"review": review}


def _now() -> datetime:
    return datetime.now(UTC)


def run_once(factory: sessionmaker[Session], now: Callable[[], datetime] = _now) -> bool:
    """Recover stuck jobs, then run at most one due job. Returns True if a job ran."""
    recovered = recover_stuck_jobs(factory, now())
    if recovered:
        logger.warning("recovered %d jobs stuck in running", recovered)
    job = claim_job(factory, now())
    if job is None:
        return False
    try:
        HANDLERS[job.kind](job.payload)
    except Exception as exc:
        retry_at = fail_job(factory, job, f"{type(exc).__name__}: {exc}", now())
        if retry_at is None:
            logger.exception(
                "job %d %s dead after %d attempts delivery=%s",
                job.id,
                job.kind,
                job.attempts,
                job.payload.get("delivery_id"),
            )
        else:
            logger.warning(
                "job %d %s failed attempt %d, retry at %s: %s delivery=%s",
                job.id,
                job.kind,
                job.attempts,
                retry_at.isoformat(),
                type(exc).__name__,
                job.payload.get("delivery_id"),
            )
        return True
    finish_job(factory, job.id)
    logger.info("job %d %s done", job.id, job.kind)
    return True


def run_forever(factory: Callable[[], sessionmaker[Session]], stop: threading.Event) -> None:
    """The worker loop: keep running jobs, sleep when the queue is empty, never crash."""
    while not stop.is_set():
        try:
            if run_once(factory()):
                continue
        except Exception:
            # A database outage must not kill the thread; try again after the pause.
            logger.exception("worker loop error")
        stop.wait(POLL_SECONDS)
