import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cache
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from redline.comments import already_reviewed, place_comments, post_review
from redline.config import fetch_config
from redline.events import bot_login
from redline.github_app import GitHubApp, make_http
from redline.jobs import claim_job, fail_job, finish_job, recover_stuck_jobs
from redline.pr_files import fetch_contents, fetch_pr_files
from redline.review import MAX_FINDINGS, analyze_pull_request, select_files
from redline.store import fail_review, save_review, saved_settings
from redline.threads import fixed_threads, resolve_threads, review_threads, split

logger = logging.getLogger("redline.worker")

POLL_SECONDS = 2.0

Handler = Callable[[dict[str, Any]], None]


@cache
def github() -> GitHubApp:
    # One app per process so installation tokens stay cached between jobs.
    return GitHubApp.from_env(make_http())


def own_bot() -> str:
    slug = os.environ.get("GITHUB_APP_SLUG", "")
    if not slug:
        raise RuntimeError("GITHUB_APP_SLUG must be set")
    return bot_login(slug)


def review(payload: dict[str, Any]) -> None:
    start = time.perf_counter()
    app, installation, repo, bot = github(), payload["installation_id"], payload["repo"], own_bot()
    enabled, dashboard = saved_settings(payload["repo_id"]) or (True, None)
    if not enabled:  # FR-20: switched off in the dashboard
        logger.info(
            "review skipped: turned off in the dashboard delivery=%s repo=%s pr=%d",
            payload.get("delivery_id"),
            repo,
            payload["pr_number"],
        )
        if "review_id" in payload:
            fail_review(payload["review_id"])
        return
    # Also makes a retry safe when GitHub took the review but the answer was lost. A rerun asked
    # for in the dashboard reviews the same commit again on purpose.
    # shortcut: so a rerun retried after GitHub took it but the save failed posts twice; rare,
    # store the posted review ID before saving if it shows up.
    if "review_id" not in payload and already_reviewed(app, payload, bot):
        logger.info(
            "review skipped: head commit already reviewed delivery=%s repo=%s pr=%d sha=%s",
            payload.get("delivery_id"),
            repo,
            payload["pr_number"],
            payload["head_sha"],
        )
        return
    files = fetch_pr_files(app, installation, repo, payload["pr_number"])
    # Jobs queued before base_sha existed read the default branch.
    config = fetch_config(app, installation, repo, payload.get("base_sha"), dashboard)
    if config.problems:
        logger.warning("invalid %s, using defaults: %s", config.source, "; ".join(config.problems))
    analyzed, _ = select_files(files, config)  # no full texts for skipped files
    contents = fetch_contents(app, installation, repo, payload["head_sha"], analyzed)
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
    result = analyze_pull_request(files, contents, config)
    shown = result.findings[:MAX_FINDINGS]  # most severe first
    inline, unplaced = place_comments(shown, result.diffs)
    threads = review_threads(app, payload, bot)
    new, commented = split(inline, threads)
    fixed = fixed_threads(result.findings, threads)  # all findings: a hidden one is not fixed
    logger.info(
        "review found %d findings (%d new inline, %d already commented, %d for the summary, "
        "%d fixed, %d skipped files) config=%s preset=%s min_severity=%s",
        len(result.findings),
        len(new),
        len(commented),
        len(unplaced),
        len(fixed),
        len(result.skipped),
        config.source,
        config.config.preset,
        config.config.severity,
    )
    github_review_id, summary = post_review(
        app,
        payload,
        result,
        new,
        unplaced,
        commented=len(commented),
        fixed=[(t.rule_id, t.path) for t in fixed],
        hidden=len(result.findings) - len(shown),
    )
    resolve_threads(app, payload, fixed)
    # shortcut: saved after posting, so if this save fails the retry sees the posted review and
    # skips, and the dashboard misses this one review; GitHub still has it.
    saved = save_review(
        payload,
        result.findings,
        github_review_id,
        int((time.perf_counter() - start) * 1000),
        summary=summary,
    )
    if not saved:
        logger.warning("review already stored delivery=%s", payload.get("delivery_id"))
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
            if "review_id" in job.payload:
                fail_review(job.payload["review_id"], factory)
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
