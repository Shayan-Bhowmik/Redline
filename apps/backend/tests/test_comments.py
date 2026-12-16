"""Findings become one posted review: comments on the intended line, the rest in the summary.

Replayed from GitHub API fixtures through respx; nothing reaches GitHub.
"""

import base64
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from conftest import PullRequestState

from redline.analysis import Finding
from redline.comments import comment_payload, place_comments, post_review
from redline.config import ActiveConfig, RepoConfig, load_config
from redline.diff import parse_patch
from redline.github_app import API_URL, GitHubApp
from redline.pr_files import fetch_contents, fetch_pr_files
from redline.review import ReviewResult, analyze_pull_request

REPO = "Shayan-Bhowmik/redline-sandbox"
FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "github" / "pr_review.json").read_text(encoding="utf-8")
)
CONTENTS: dict[str, str] = FIXTURE["contents"]


def contents_response(text: str) -> dict[str, Any]:
    """GET /repos/{o}/{r}/contents/{path} for a regular file."""
    raw = text.encode()
    return {
        "type": "file",
        "encoding": "base64",
        "size": len(raw),
        "content": base64.b64encode(raw).decode(),
    }


def mock_pull_request(router: respx.MockRouter) -> None:
    router.get(f"{API_URL}/repos/{REPO}/pulls/9/files").mock(
        return_value=httpx.Response(200, json=FIXTURE["files"])
    )
    for path, text in CONTENTS.items():
        router.get(f"{API_URL}/repos/{REPO}/contents/{path}").mock(
            return_value=httpx.Response(200, json=contents_response(text))
        )


def replay(github: tuple[GitHubApp, respx.MockRouter]) -> list[Finding]:
    app, router = github
    mock_pull_request(router)
    files = fetch_pr_files(app, 42, REPO, 9)
    result = analyze_pull_request(
        files, fetch_contents(app, 42, REPO, "head", files), load_config("preset: strict\n")
    )
    comments, unplaced = place_comments(result.findings, result.diffs)
    assert unplaced == []
    return comments


def test_every_comment_lands_on_the_intended_line(
    github: tuple[GitHubApp, respx.MockRouter],
) -> None:
    comments = replay(github)
    placed = {(c.path, c.line, c.rule_id) for c in comments}
    assert placed == {
        ("infra/main.tf", 8, "TF001"),  # new file
        # Two lines deleted above: new-file line 26, not the old file's 28.
        (".github/workflows/ci.yml", 26, "GHA001"),
        ("Dockerfile", 1, "DKR002"),  # renamed file, changed line: the new name and new line
        ("app/tools.py", 8, "PY001"),  # CRLF endings, "\ No newline" markers in the patch
    }
    intended = {
        "infra/main.tf": 'cidr_blocks = ["0.0.0.0/0"]',
        ".github/workflows/ci.yml": "uses: example-org/setup-tool@v2",
        "Dockerfile": "FROM python:latest",
        "app/tools.py": "return eval(text)",
    }
    for comment in comments:  # checked against the file text, independent of the diff parser
        assert intended[comment.path] in CONTENTS[comment.path].splitlines()[comment.line - 1]
        assert comment_payload(comment)["side"] == "RIGHT"


def test_problem_on_an_unchanged_line_gets_no_comment(
    github: tuple[GitHubApp, respx.MockRouter],
) -> None:
    lines = {c.line for c in replay(github) if c.path == ".github/workflows/ci.yml"}
    assert "example-org/cache-action@v3" in CONTENTS[".github/workflows/ci.yml"].splitlines()[24]
    assert 25 not in lines  # unpinned too, but a context line this PR did not change


def finding(path: str, line: int, suggestion: str | None = None) -> Finding:
    return Finding.of("PY001", path, line, "`eval` runs code.", suggestion)


DIFFS = {"a.py": parse_patch("@@ -1,2 +1,3 @@\n x = 1\n-y = 2\n+y = 3\n+z = eval(s)")}


def test_lines_the_diff_cannot_anchor_go_to_the_summary() -> None:
    inside = finding("a.py", 3)
    context = finding("a.py", 1)
    outside, deleted_old_number = finding("a.py", 9), finding("a.py", 4)
    other_file = finding("b.py", 3)
    comments, unplaced = place_comments(
        [inside, context, outside, deleted_old_number, other_file], DIFFS
    )
    assert [(c.path, c.line) for c in comments] == [("a.py", 3), ("a.py", 1)]
    assert unplaced == [outside, deleted_old_number, other_file]


def test_payload_is_what_the_reviews_api_takes() -> None:
    (comment,), _ = place_comments([finding("a.py", 3, "Use `ast.literal_eval`.")], DIFFS)
    assert comment_payload(comment) == {
        "path": "a.py",
        "line": 3,
        "side": "RIGHT",
        "body": "**PY001** (high): `eval` runs code.\n\nUse `ast.literal_eval`.\n\n"
        "<!-- redline:PY001 -->",
    }


REVIEWS = f"{API_URL}/repos/{REPO}/pulls/9/reviews"


def result(*findings: Finding) -> ReviewResult:
    return ReviewResult(list(findings), [], ActiveConfig(RepoConfig(), "defaults"), DIFFS)


JOB = {
    "installation_id": 42,
    "repo": REPO,
    "repo_id": 9001,
    "account": "octo",
    "pr_number": 9,
    "head_sha": "abc",
    "delivery_id": "d-7",
}


def sent(route: respx.Route, call: int = 0) -> dict[str, Any]:
    return dict(json.loads(route.calls[call].request.content))


def test_valid_and_invalid_positions_post_one_review(
    github: tuple[GitHubApp, respx.MockRouter],
) -> None:
    app, router = github
    route = router.post(REVIEWS).mock(return_value=httpx.Response(200, json={"id": 1}))
    inline, unplaced = place_comments([finding("a.py", 3), finding("a.py", 9)], DIFFS)
    posted = post_review(app, JOB, result(*inline, *unplaced), inline, unplaced)
    assert route.call_count == 1
    review = sent(route)
    assert posted == (1, review["body"])  # the dashboard stores exactly what was posted
    assert (review["commit_id"], review["event"]) == ("abc", "COMMENT")
    assert [(c["path"], c["line"]) for c in review["comments"]] == [("a.py", 3)]
    assert "1 as inline comments, 1 listed below" in review["body"]
    assert "`a.py:9`" in review["body"]  # the finding the diff could not anchor


def test_rejected_positions_move_to_the_summary_and_are_logged(
    github: tuple[GitHubApp, respx.MockRouter], caplog: pytest.LogCaptureFixture
) -> None:
    app, router = github
    rejected = {"message": "Unprocessable Entity", "errors": ["Line could not be resolved"]}
    route = router.post(REVIEWS).mock(
        side_effect=[httpx.Response(422, json=rejected), httpx.Response(200, json={"id": 2})]
    )
    posted = post_review(
        app,
        JOB,
        result(finding("a.py", 3), finding("a.py", 9)),
        [finding("a.py", 3)],
        [finding("a.py", 9)],
    )
    assert route.call_count == 2
    retry = sent(route, 1)
    assert posted == (2, retry["body"])  # the summary that was accepted, not the rejected one
    assert "comments" not in retry and retry["event"] == "COMMENT"
    assert "`a.py:3`" in retry["body"] and "`a.py:9`" in retry["body"]
    assert "could not place the inline comments" in retry["body"]
    assert "Line could not be resolved" in caplog.text
    assert "delivery=d-7" in caplog.text


@pytest.mark.parametrize(
    ("status", "inline"), [(500, [finding("a.py", 3)]), (403, [finding("a.py", 3)]), (422, [])]
)
def test_other_failures_raise_so_the_job_retries(
    github: tuple[GitHubApp, respx.MockRouter], status: int, inline: list[Finding]
) -> None:
    app, router = github
    route = router.post(REVIEWS).mock(return_value=httpx.Response(status, json={}))
    with pytest.raises(httpx.HTTPStatusError):
        post_review(app, JOB, result(), inline, [finding("a.py", 9)])
    assert route.call_count == 1  # no fallback: a summary-only review would fail the same way


def test_no_findings_still_posts_a_review(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, router = github
    route = router.post(REVIEWS).mock(return_value=httpx.Response(200, json={"id": 3}))
    post_review(app, JOB, result(), [], [])
    assert "No issues found on the changed lines." in sent(route)["body"]
    assert sent(route)["comments"] == []


def test_worker_posts_the_fixture_review_with_its_delivery_id(
    github: tuple[GitHubApp, respx.MockRouter],
    pr_state: Callable[[int], PullRequestState],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from redline import worker

    app, router = github
    pr_state(9)
    monkeypatch.setattr(worker, "github", lambda: app)
    mock_pull_request(router)
    router.get(f"{API_URL}/repos/{REPO}/contents/.redline.yml").mock(
        return_value=httpx.Response(200, json=contents_response("preset: strict\n"))
    )
    route = router.post(REVIEWS).mock(return_value=httpx.Response(200, json={"id": 4}))
    caplog.set_level(logging.INFO, logger="redline.worker")
    worker.review({**JOB, "base_sha": "base"})
    lines = {(c["path"], c["line"]) for c in sent(route)["comments"]}
    assert lines == {
        ("infra/main.tf", 8),
        (".github/workflows/ci.yml", 26),
        ("Dockerfile", 1),
        ("app/tools.py", 8),
    }
    assert "review posted delivery=d-7" in caplog.text
