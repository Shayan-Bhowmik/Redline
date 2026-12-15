"""Redline's earlier comments on a pull request, so a re-review never reposts them (FR-16).

Review threads come from the GraphQL API: it is the only API that says whether a thread is
resolved or outdated, and the only one that can resolve it. A thread is Redline's when its
first comment was written by the app's bot and carries the hidden rule marker.
"""

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from redline.analysis import Finding
from redline.github_app import GitHubApp

logger = logging.getLogger("redline.review")

MARKER = re.compile(r"<!-- redline:([A-Z]+[0-9]{3}) -->")

THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id isResolved isOutdated path line
          comments(first: 1) { nodes { body author { login } } }
        }
      }
    }
  }
}
"""

RESOLVE = """
mutation($id: ID!) { resolveReviewThread(input: {threadId: $id}) { thread { id } } }
"""


def marker(rule_id: str) -> str:
    """Hidden in each inline comment so a later review knows which rule it was."""
    return f"<!-- redline:{rule_id} -->"


@dataclass(frozen=True)
class Thread:
    id: str
    path: str
    line: int | None  # line in the current diff; None once outdated
    rule_id: str
    resolved: bool
    outdated: bool

    def key(self) -> tuple[str, int | None, str]:
        return self.path, None if self.outdated else self.line, self.rule_id


def review_threads(app: GitHubApp, job: Mapping[str, Any], bot: str) -> list[Thread]:
    """Every review thread Redline started on this pull request, following pagination."""
    owner, name = job["repo"].split("/", 1)
    token = app.installation_token(job["installation_id"])
    found: list[Thread] = []
    after: str | None = None
    while True:
        variables = {"owner": owner, "name": name, "number": job["pr_number"], "after": after}
        data = app.graphql(THREADS_QUERY, variables, token)
        page = data["repository"]["pullRequest"]["reviewThreads"]
        found += [t for node in page["nodes"] if (t := _ours(node, bot))]
        if not page["pageInfo"]["hasNextPage"]:
            return found
        after = page["pageInfo"]["endCursor"]


def _ours(node: Mapping[str, Any], bot: str) -> Thread | None:
    first = (node["comments"]["nodes"] or [None])[0]
    if not first or not first.get("author"):
        return None
    # GraphQL shows a bot's login without the "[bot]" that REST and webhooks add.
    login = str(first["author"]["login"]).lower().removesuffix("[bot]")
    rule = MARKER.search(first["body"] or "")
    if login != bot.lower().removesuffix("[bot]") or not rule:
        return None
    return Thread(
        node["id"], node["path"], node["line"], rule[1], node["isResolved"], node["isOutdated"]
    )


def split(
    inline: Iterable[Finding], threads: Iterable[Thread]
) -> tuple[list[Finding], list[Finding]]:
    """(new, already_commented): a finding with a thread on its path, line and rule is not new.

    A thread the author resolved by hand still counts, so Redline does not repeat itself.
    """
    keys = {t.key() for t in threads}
    new: list[Finding] = []
    seen: list[Finding] = []
    for finding in inline:
        (seen if (finding.path, finding.line, finding.rule_id) in keys else new).append(finding)
    return new, seen


def fixed_threads(findings: Iterable[Finding], threads: Iterable[Thread]) -> list[Thread]:
    """Open threads whose finding is gone: fixed, or moved (the moved one is commented anew)."""
    current = {(f.path, f.line, f.rule_id) for f in findings}
    return [t for t in threads if not t.resolved and t.key() not in current]


def resolve_threads(app: GitHubApp, job: Mapping[str, Any], threads: list[Thread]) -> None:
    """Mark fixed threads resolved. A failure is logged, never fatal: the review is posted."""
    if not threads:
        return
    token = app.installation_token(job["installation_id"])
    for thread in threads:
        try:
            app.graphql(RESOLVE, {"id": thread.id}, token)
        except Exception as exc:
            logger.warning(
                "could not resolve thread %s on %s (%s) delivery=%s",
                thread.id,
                thread.path,
                type(exc).__name__,
                job.get("delivery_id"),
            )
