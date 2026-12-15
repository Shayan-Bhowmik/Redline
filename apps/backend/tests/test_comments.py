"""Findings become review comments on the intended line: replayed from GitHub API fixtures."""

import base64
import json
from pathlib import Path
from typing import Any

import httpx
import respx

from redline.analysis import Finding
from redline.comments import ReviewComment, place_comments
from redline.config import load_config
from redline.diff import parse_patch
from redline.github_app import API_URL, GitHubApp
from redline.pr_files import fetch_contents, fetch_pr_files
from redline.review import analyze_pull_request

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


def replay(github: tuple[GitHubApp, respx.MockRouter]) -> list[ReviewComment]:
    app, router = github
    router.get(f"{API_URL}/repos/{REPO}/pulls/9/files").mock(
        return_value=httpx.Response(200, json=FIXTURE["files"])
    )
    for path, text in CONTENTS.items():
        router.get(f"{API_URL}/repos/{REPO}/contents/{path}").mock(
            return_value=httpx.Response(200, json=contents_response(text))
        )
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
    placed = {(c.path, c.line, c.body.split("**")[1]) for c in comments}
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
        assert comment.payload()["side"] == "RIGHT"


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
    assert comment.payload() == {
        "path": "a.py",
        "line": 3,
        "side": "RIGHT",
        "body": "**PY001** (high): `eval` runs code.\n\nUse `ast.literal_eval`.",
    }
