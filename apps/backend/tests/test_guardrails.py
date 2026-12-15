"""Guardrails (FR-12, FR-17): skipped file kinds, size caps, findings cap, and a 5,000-line PR."""

import json
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import respx
from conftest import SANDBOX, PullRequestState, thread_node
from test_comments import contents_response

from redline.config import load_config
from redline.github_app import API_URL, GitHubApp
from redline.pr_files import ChangedFile
from redline.review import MAX_FILE_CHANGES, MAX_FINDINGS, MAX_TOTAL_CHANGES, select_files
from redline.summary import MAX_BYTES

DEFAULTS = load_config(None)


def changed(name: str, lines: int = 1, patch: str | None = "@@ -0,0 +1 @@\n+x") -> ChangedFile:
    return ChangedFile(name, "added", lines, 0, patch)


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("package-lock.json", "lockfile"),
        ("web/yarn.lock", "lockfile"),
        ("infra/.terraform.lock.hcl", "lockfile"),
        ("go.sum", "lockfile"),
        ("node_modules/left-pad/index.js", "generated file"),
        ("third_party/vendor/lib.py", "generated file"),
        ("static/app.min.js", "generated file"),
        ("static/app.js.map", "generated file"),
        ("api/user_pb2.py", "generated file"),
        ("api/user.pb.go", "generated file"),
        ("src/schema.generated.ts", "generated file"),
        ("docs/Logo.PNG", "binary file"),
        ("release/tool.exe", "binary file"),
    ],
)
def test_skipped_kinds(path: str, reason: str) -> None:
    assert select_files([changed(path)], DEFAULTS) == ([], [(path, reason)])


@pytest.mark.parametrize(
    "path",
    [
        "dist/config.tf",  # dist/ and build/ can hold real config
        "vendors.tf",  # not a vendor/ folder
        "lockfile.py",
        "Makefile",  # no extension is not binary
        "scripts/bin",  # a name that equals a binary extension is not one
        "db",
        "src/map.py",
        ".github/workflows/min.js.yml",
    ],
)
def test_ordinary_files_are_reviewed(path: str) -> None:
    file = changed(path)
    assert select_files([file], DEFAULTS) == ([file], [])


def test_size_caps() -> None:
    big = changed("big.tf", MAX_FILE_CHANGES + 1)
    no_patch = changed("huge.tf", patch=None)
    removed = ChangedFile("gone.tf", "removed", 0, 10, "@@ -1 +0,0 @@\n-x")
    per_file = MAX_FILE_CHANGES - 100
    fitting = [changed(f"f{i}.tf", per_file) for i in range(MAX_TOTAL_CHANGES // per_file)]
    late = changed("late.tf", per_file)
    small = changed("small.tf", 1)  # still fits after the one that did not
    analyzed, skipped = select_files([big, no_patch, removed, *fitting, late, small], DEFAULTS)
    assert analyzed == [*fitting, small]
    assert skipped == [
        ("big.tf", f"too large to review ({MAX_FILE_CHANGES + 1:,} changed lines, limit 2,000)"),
        ("huge.tf", "no diff from GitHub (binary, too large or only renamed)"),
        ("late.tf", "review size limit reached (10,000 changed lines)"),
    ]


def test_ignore_setting_wins_over_other_reasons() -> None:
    config = load_config("ignore: ['*.lock']\n")
    assert select_files([changed("yarn.lock")], config)[1] == [("yarn.lock", "ignored by settings")]


def added(lines: list[str]) -> str:
    return f"@@ -0,0 +1,{len(lines)} @@\n" + "\n".join(f"+{line}" for line in lines)


def entry(name: str, lines: list[str] | None, count: int | None = None) -> dict[str, Any]:
    size = len(lines) if lines is not None else (count or 0)
    item = {"filename": name, "status": "added", "additions": size, "deletions": 0}
    return item | ({"patch": added(lines)} if lines is not None else {})


def test_5000_line_pull_request_completes_within_limits(
    github: tuple[GitHubApp, respx.MockRouter],
    pr_state: Callable[[int], PullRequestState],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from redline import worker

    app, router = github
    state = pr_state(5)
    # A comment from an earlier review on a finding the cap now hides: not fixed, so kept open.
    state.threads = [thread_node(".github/workflows/ci.yml", 6, "GHA001", id="T-hidden")]
    rules = [
        line
        for i in range(100)  # 100 resources, each SSH open to the internet (TF001, critical)
        for line in (
            f'resource "aws_security_group" "sg{i}" {{',
            f'  name = "sg{i}"',
            "  ingress {",
            "    from_port   = 22",
            "    to_port     = 22",
            '    protocol    = "tcp"',
            '    cidr_blocks = ["0.0.0.0/0"]',
            "  }",
            "}",
            "",
        )
    ]
    workflow = ["on: push", "jobs:", "  build:", "    runs-on: ubuntu-latest", "    steps:"]
    workflow += ["      - uses: example-org/tool@v1"] * 95  # GHA001, medium
    texts = {"infra/rules.tf": rules, ".github/workflows/ci.yml": workflow}
    files = [
        entry("package-lock.json", ["{}"] * 1_500),
        entry("web/app.min.js", ["x=1"] * 300),
        entry("docs/diagram.png", None),
        entry("data/seed.py", ["ROWS.append(1)"] * 2_100),
        entry("infra/rules.tf", rules),
        entry(".github/workflows/ci.yml", workflow),
    ]
    assert sum(f["additions"] for f in files) == 5_000
    router.get(f"{API_URL}/repos/{SANDBOX}/pulls/5/files").mock(
        return_value=httpx.Response(200, json=files)
    )
    fetched: list[str] = []

    def content(request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/contents/", 1)[1]
        fetched.append(path)
        if path == ".redline.yml":
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json=contents_response("\n".join(texts[path]) + "\n"))

    router.get(url__regex=rf"{API_URL}/repos/{SANDBOX}/contents/.+").mock(side_effect=content)
    posted = router.post(f"{API_URL}/repos/{SANDBOX}/pulls/5/reviews").mock(
        return_value=httpx.Response(200, json={"id": 1})
    )
    monkeypatch.setattr(worker, "github", lambda: app)

    start = time.perf_counter()
    worker.review(
        {
            "installation_id": 42,
            "repo": SANDBOX,
            "repo_id": 9001,
            "account": "octo",
            "pr_number": 5,
            "head_sha": "h",
            "base_sha": "b",
        }
    )
    elapsed = time.perf_counter() - start

    review = json.loads(posted.calls[0].request.content)
    assert posted.call_count == 1
    assert len(review["comments"]) == MAX_FINDINGS
    assert {c["body"].split("**")[1] for c in review["comments"]} == {"TF001"}  # most severe
    body = review["body"]
    assert "**197 issue(s)**" in body  # 100 TF001, 95 GHA001, GHA006 and GHA007
    assert "Only the 50 most severe are shown; 147 more were found." in body
    assert "Skipped files (4)" in body
    for line in (
        "- `package-lock.json`: lockfile",
        "- `web/app.min.js`: generated file",
        "- `docs/diagram.png`: binary file",
        "- `data/seed.py`: too large to review (2,100 changed lines, limit 2,000)",
    ):
        assert line in body
    assert len(body.encode()) <= MAX_BYTES
    assert sorted(fetched) == sorted([".redline.yml", *texts])  # no text fetched for skips
    assert state.resolved == []
    assert elapsed < 20, f"took {elapsed:.1f} s"
