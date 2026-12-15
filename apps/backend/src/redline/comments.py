"""Place findings on the pull request diff and post them as one review.

GitHub anchors a comment by `line` and `side` (the older `position` field is closing down).
Findings are on new-file lines, so the side is always RIGHT and `line` is the new-file line
number; GitHub only accepts lines the diff shows.
"""

import logging
from collections.abc import Iterable, Mapping
from typing import Any

import httpx

from redline.analysis import Finding
from redline.diff import FileDiff
from redline.github_app import GitHubApp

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
    return f"{text}\n\n{finding.suggestion}" if finding.suggestion else text


def summary(inline: int, listed: list[Finding], rejected: bool = False) -> str:
    """The review body. P3-03 adds counts by severity, rules, skipped files and settings."""
    total = inline + len(listed)
    if not total:
        return "## Redline review\n\nNo issues found on the changed lines."
    lines = [
        "## Redline review",
        "",
        f"Found {total} issue(s) on the changed lines: {inline} as inline comments, "
        f"{len(listed)} listed below.",
    ]
    if rejected:
        lines += ["", "GitHub could not place the inline comments on this diff, so all are listed."]
    if listed:
        lines.append("")
        lines += [
            f"- **{f.rule_id}** ({f.severity}) `{f.path}:{f.line}`: {f.message}" for f in listed
        ]
    return "\n".join(lines)


def post_review(
    app: GitHubApp, job: Mapping[str, Any], inline: list[Finding], unplaced: list[Finding]
) -> None:
    """Post one COMMENT review on the head commit.

    GitHub rejects the whole review (422) if any comment cannot be placed and does not say
    which one, so the fallback posts again with every finding in the summary (FR-15).
    """
    token = app.installation_token(job["installation_id"])
    path = f"/repos/{job['repo']}/pulls/{job['pr_number']}/reviews"
    review = {"commit_id": job["head_sha"], "event": "COMMENT"}
    try:
        app.post(
            path,
            token,
            {
                **review,
                "body": summary(len(inline), unplaced),
                "comments": [comment_payload(f) for f in inline],
            },
        )
        return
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
    app.post(path, token, {**review, "body": summary(0, inline + unplaced, rejected=True)})


def _reason(response: httpx.Response) -> str:
    """GitHub's error text, short; it names the problem, never a secret."""
    try:
        data = response.json()
    except ValueError:
        return "no details"
    return str(data.get("errors") or data.get("message") or "no details")[:200]
