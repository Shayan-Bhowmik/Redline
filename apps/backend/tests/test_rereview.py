"""Re-reviews on new commits: no reposted comments, fixed findings resolved, one review per head.

The worker runs end to end against fakes of GitHub's REST and GraphQL APIs (respx).
"""

import copy
import json
import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import respx
from conftest import BOT_SLUG, SANDBOX, PullRequestState, thread_node
from test_comments import FIXTURE, contents_response

from redline.github_app import API_URL, GitHubApp, GraphQLError
from redline.threads import review_threads

PR = 9
JOB = {
    "installation_id": 42,
    "repo": SANDBOX,
    "repo_id": 9001,
    "account": "octo",
    "pr_number": PR,
    "base_sha": "base",
}
OURS = f"{BOT_SLUG}[bot]"
# The four findings of the fixture pull request, as threads GitHub keeps after review one.
FIRST_REVIEW = [
    thread_node("infra/main.tf", 8, "TF001", id="T-tf"),
    thread_node(".github/workflows/ci.yml", 26, "GHA001", id="T-gha"),
    thread_node("Dockerfile", 1, "DKR002", id="T-dkr"),
    thread_node("app/tools.py", 8, "PY001", id="T-py"),
]


class PullRequest:
    """The fixture pull request; tests change its files between pushes."""

    def __init__(self, github: tuple[GitHubApp, respx.MockRouter], state: PullRequestState):
        self.app, router = github
        self.state = state
        self.files = copy.deepcopy(FIXTURE["files"])
        self.contents: dict[str, str] = dict(FIXTURE["contents"])
        router.get(f"{API_URL}/repos/{SANDBOX}/pulls/{PR}/files").mock(
            side_effect=lambda request: httpx.Response(200, json=self.files)
        )
        router.get(url__regex=rf"{API_URL}/repos/{SANDBOX}/contents/.+").mock(
            side_effect=self._contents
        )
        self.posted = router.post(f"{API_URL}/repos/{SANDBOX}/pulls/{PR}/reviews").mock(
            return_value=httpx.Response(200, json={"id": 1})
        )

    def _contents(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/contents/", 1)[1]
        if path == ".redline.yml":
            return httpx.Response(200, json=contents_response("preset: strict\n"))
        return httpx.Response(200, json=contents_response(self.contents[path]))

    def replace(self, path: str, old: str, new: str) -> None:
        """A push that edits one line of a file the pull request already changes."""
        self.contents[path] = self.contents[path].replace(old, new)
        entry = next(f for f in self.files if f["filename"] == path)
        entry["patch"] = entry["patch"].replace(old, new)

    def push(self, head: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any] | None:
        """Run the review job for `head`; the posted review, or None if nothing was posted."""
        from redline import worker

        monkeypatch.setattr(worker, "github", lambda: self.app)
        before = self.posted.call_count
        worker.review({**JOB, "head_sha": head, "delivery_id": f"d-{head}"})
        if self.posted.call_count == before:
            return None
        self.state.reviews.append({"user": {"login": OURS}, "commit_id": head})
        return dict(json.loads(self.posted.calls[-1].request.content))


@pytest.fixture
def pull(
    github: tuple[GitHubApp, respx.MockRouter], pr_state: Callable[[int], PullRequestState]
) -> PullRequest:
    return PullRequest(github, pr_state(PR))


def placed(review: dict[str, Any]) -> set[tuple[str, int]]:
    return {(c["path"], c["line"]) for c in review["comments"]}


def test_pushing_a_fix_lowers_the_count_and_resolves_its_comment(
    pull: PullRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = pull.push("h1", monkeypatch)
    assert first and len(first["comments"]) == 4 and "**4 issue(s)**" in first["body"]
    pull.state.threads = FIRST_REVIEW  # what GitHub now holds
    pull.replace("infra/main.tf", '["0.0.0.0/0"]', '["10.0.0.0/8"]')
    second = pull.push("h2", monkeypatch)
    assert second is not None
    assert second["comments"] == []  # the other three are already on the pull request
    assert "**3 issue(s)**" in second["body"] and "3 already commented" in second["body"]
    assert "### Fixed since the last review (1)" in second["body"]
    assert "- **TF001** in `infra/main.tf`" in second["body"]
    assert pull.state.resolved == ["T-tf"]


def test_unrelated_push_creates_no_duplicates(
    pull: PullRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    pull.push("h1", monkeypatch)
    pull.state.threads = FIRST_REVIEW
    second = pull.push("h2", monkeypatch)  # a new head commit, same findings
    assert second is not None and second["comments"] == []
    assert "**4 issue(s)**" in second["body"] and "4 already commented" in second["body"]
    assert "Fixed since" not in second["body"] and pull.state.resolved == []


def test_one_review_per_head_commit(
    pull: PullRequest, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="redline.worker")
    assert pull.push("h1", monkeypatch) is not None
    # A reopened pull request, or a retry after GitHub took the review but the answer was lost.
    assert pull.push("h1", monkeypatch) is None
    assert pull.posted.call_count == 1
    assert "head commit already reviewed delivery=d-h1" in caplog.text


def test_other_reviewers_on_the_same_commit_do_not_count(
    pull: PullRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    pull.state.reviews = [
        {"user": {"login": "octocat"}, "commit_id": "h1"},
        {"user": None, "commit_id": "h1"},  # a deleted account
        {"user": {"login": OURS}, "commit_id": "h0"},  # Redline, but an older head
    ]
    assert pull.push("h1", monkeypatch) is not None


def test_only_redline_threads_on_the_same_line_and_rule_count(
    pull: PullRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    pull.state.threads = [
        # Someone copied the marker: not Redline's, so TF001 is still commented.
        thread_node("infra/main.tf", 8, "TF001", id="T-fake", author="octocat"),
        # Resolved by the author by hand, finding still there: not repeated, not touched.
        thread_node("Dockerfile", 1, "DKR002", id="T-dkr", resolved=True),
        # Outdated by a later push while the problem stayed: commented anew, old one resolved,
        # even if GitHub still reports a line for it.
        thread_node(".github/workflows/ci.yml", 26, "GHA001", id="T-old", outdated=True),
        # Already resolved and its finding gone: nothing to do.
        thread_node("gone.tf", 3, "TF001", id="T-done", resolved=True),
        # Same line, other rule: PY001 is still new.
        thread_node("app/tools.py", 8, "PY004", id="T-other"),
    ]
    review = pull.push("h2", monkeypatch)
    assert review is not None
    assert placed(review) == {
        ("infra/main.tf", 8),
        (".github/workflows/ci.yml", 26),
        ("app/tools.py", 8),
    }
    assert "1 already commented" in review["body"]
    assert sorted(pull.state.resolved) == ["T-old", "T-other"]  # their findings are gone


def test_a_failed_resolve_is_logged_and_the_review_still_posts(
    pull: PullRequest, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pull.state.threads = [thread_node("gone.tf", 3, "TF001", id="T-gone")]
    pull.state.fail_resolve = True
    assert pull.push("h2", monkeypatch) is not None
    assert "could not resolve thread T-gone on gone.tf (GraphQLError) delivery=d-h2" in caplog.text


def test_threads_are_read_across_pages(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, router = github
    pages: list[dict[str, Any]] = [
        {"hasNextPage": True, "endCursor": "c1", "nodes": [thread_node("a.tf", 1, "TF001")]},
        {"hasNextPage": False, "endCursor": None, "nodes": [thread_node("b.tf", 2, "TF002")]},
    ]
    seen: list[Any] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["variables"]["after"])
        page = pages[len(seen) - 1]
        connection = {
            "pageInfo": {k: page[k] for k in ("hasNextPage", "endCursor")},
            "nodes": page["nodes"],
        }
        data = {"repository": {"pullRequest": {"reviewThreads": connection}}}
        return httpx.Response(200, json={"data": data})

    router.post(f"{API_URL}/graphql").mock(side_effect=answer)
    threads = review_threads(app, {**JOB, "head_sha": "h"}, OURS)
    assert [t.path for t in threads] == ["a.tf", "b.tf"] and seen == [None, "c1"]


def test_graphql_errors_raise(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, router = github
    router.post(f"{API_URL}/graphql").mock(
        return_value=httpx.Response(200, json={"errors": [{"message": "Could not resolve"}]})
    )
    with pytest.raises(GraphQLError, match="Could not resolve"):
        review_threads(app, {**JOB, "head_sha": "h"}, OURS)
