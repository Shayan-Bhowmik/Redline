"""Place findings on the pull request diff and post them as one review.

GitHub anchors a comment by `line` and `side` (the older `position` field is closing down).
Findings are on new-file lines, so the side is always RIGHT and `line` is the new-file line
number; GitHub only accepts lines the diff shows.
"""

import logging
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import httpx

from redline.analysis import Finding
from redline.diff import FileDiff
from redline.github_app import GitHubApp
from redline.review import ReviewResult
from redline.summary import render
from redline.threads import marker

logger = logging.getLogger("redline.review")


def place_comments(
    findings: Iterable[Finding], diffs: Mapping[str, FileDiff]
) -> tuple[list[Finding], list[Finding]]:
    """(inline, unplaced): findings the diff can anchor, and the rest for the summary (FR-15)."""
    inline: list[Finding] = []
    unplaced: list[Finding] = []
    for finding in findings:
        diff = diffs.get(finding.path)
        if diff is None or finding.line not in diff.commentable:
            unplaced.append(finding)
        else:
            inline.append(finding)
    return inline, unplaced


def comment_payload(finding: Finding) -> dict[str, str | int]:
    """One entry of the `comments` array of POST /repos/{o}/{r}/pulls/{n}/reviews."""
    return {"path": finding.path, "line": finding.line, "side": "RIGHT", "body": body(finding)}


def body(finding: Finding) -> str:
    text = f"**{finding.rule_id}** ({finding.severity}): {finding.message}"
    if finding.suggestion:
        text += f"\n\n{finding.suggestion}"
    return f"{text}\n\n{marker(finding.rule_id)}"


def already_reviewed(app: GitHubApp, job: Mapping[str, Any], bot: str) -> bool:
    """True if the bot already reviewed this head commit: one review per commit (FR-14)."""
    token = app.installation_token(job["installation_id"])
    reviews = app.get_all(f"/repos/{job['repo']}/pulls/{job['pr_number']}/reviews", token)
    return any(
        (r.get("user") or {}).get("login", "").lower() == bot.lower()
        and r.get("commit_id") == job["head_sha"]
        for r in reviews
    )


def post_review(
    app: GitHubApp,
    job: Mapping[str, Any],
    result: ReviewResult,
    inline: list[Finding],
    unplaced: list[Finding],
    commented: int = 0,
    fixed: Sequence[tuple[str, str]] = (),
    hidden: int = 0,
) -> int | None:
    """Post one COMMENT review on the head commit, with only new inline comments. Returns
    GitHub's ID of the posted review.

    `commented` counts findings that already have a comment; `fixed` is (rule, path) of
    earlier comments whose finding is gone, listed so the author sees what was resolved.

    GitHub rejects the whole review (422) if any comment cannot be placed and does not say
    which one, so the fallback posts again with every finding in the summary (FR-15).
    """
    token = app.installation_token(job["installation_id"])
    path = f"/repos/{job['repo']}/pulls/{job['pr_number']}/reviews"
    review = {"commit_id": job["head_sha"], "event": "COMMENT"}
    try:
        posted = app.post(
            path,
            token,
            {
                **review,
                "body": render(
                    result.findings,
                    len(inline),
                    unplaced,
                    result.skipped,
                    result.config,
                    commented=commented,
                    fixed=fixed,
                    hidden=hidden,
                ),
                "comments": [comment_payload(f) for f in inline],
            },
        )
        return _id(posted)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 422 or not inline:
            raise
        logger.warning(
            "GitHub rejected the review's %d inline comments (422: %s); posting them in the "
            "summary delivery=%s repo=%s pr=%s",
            len(inline),
            _reason(exc.response),
            job.get("delivery_id"),
            job["repo"],
            job["pr_number"],
        )
    listed = inline + unplaced
    body = render(
        result.findings,
        0,
        listed,
        result.skipped,
        result.config,
        rejected=True,
        commented=commented,
        fixed=fixed,
        hidden=hidden,
    )
    return _id(app.post(path, token, {**review, "body": body}))


def _id(posted: Any) -> int | None:
    return posted.get("id") if isinstance(posted, dict) else None


def _reason(response: httpx.Response) -> str:
    """GitHub's error text, short; it names the problem, never a secret."""
    try:
        data = response.json()
    except ValueError:
        return "no details"
    return str(data.get("errors") or data.get("message") or "no details")[:200]
