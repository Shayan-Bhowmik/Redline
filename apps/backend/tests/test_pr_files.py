import base64
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from redline.github_app import API_URL, GitHubApp, make_http
from redline.pr_files import (
    MAX_CONTENT_BYTES,
    MAX_FILES,
    ChangedFile,
    fetch_contents,
    fetch_pr_files,
)

FIXTURES = Path(__file__).parent / "fixtures" / "github"
REPO = "Shayan-Bhowmik/redline-sandbox"
FILES_URL = f"{API_URL}/repos/{REPO}/pulls/7/files"
TOKEN_URL = f"{API_URL}/app/installations/42/access_tokens"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture
def github(private_key: str) -> Iterator[tuple[GitHubApp, respx.MockRouter]]:
    """The app wired to a respx router; any request without a matching route fails the test."""
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    with respx.mock(assert_all_mocked=True) as router, make_http() as http:
        router.post(TOKEN_URL).mock(
            return_value=httpx.Response(201, json={"token": "ghs_test", "expires_at": expires})
        )
        yield GitHubApp("Iv23liTEST", private_key, http), router


def mock_two_pages(router: respx.MockRouter) -> respx.Route:
    page2 = f"{FILES_URL}?per_page=100&page=2"
    return router.get(FILES_URL).mock(
        side_effect=[
            httpx.Response(
                200,
                json=fixture("pr_files_page1.json"),
                headers={"Link": f'<{page2}>; rel="next", <{page2}>; rel="last"'},
            ),
            httpx.Response(200, json=fixture("pr_files_page2.json")),
        ]
    )


def by_name(files: list[ChangedFile]) -> dict[str, ChangedFile]:
    return {f.filename: f for f in files}


def test_fetches_all_125_files_across_pages(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, router = github
    route = mock_two_pages(router)
    files = fetch_pr_files(app, 42, REPO, 7)
    assert len(files) == 125
    assert len(by_name(files)) == 125  # no page fetched twice
    assert route.call_count == 2
    assert route.calls[0].request.headers["Authorization"] == "Bearer ghs_test"


def test_files_without_patch_are_kept_with_patch_none(
    github: tuple[GitHubApp, respx.MockRouter],
) -> None:
    app, router = github
    mock_two_pages(router)
    files = by_name(fetch_pr_files(app, 42, REPO, 7))
    binary = files["docs/diagram.png"]
    assert (binary.status, binary.patch) == ("added", None)
    oversized = files["infra/generated/huge.tf"]
    assert (oversized.additions, oversized.patch) == (6000, None)
    renamed = files["infra/network.tf"]
    assert (renamed.previous_filename, renamed.patch) == ("infra/net.tf", None)


def test_patches_and_statuses_preserved(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, router = github
    mock_two_pages(router)
    files = by_name(fetch_pr_files(app, 42, REPO, 7))
    assert files["Dockerfile"].status == "removed"
    assert files["Dockerfile"].patch is not None
    assert "+      - uses: actions/checkout@main" in (files[".github/workflows/ci.yml"].patch or "")
    assert files["infra/modules/m000/main.tf"].patch == (
        '@@ -0,0 +1,3 @@\n+resource "aws_s3_bucket" "b000" {\n+  bucket = "redline-demo-000"\n+}'
    )


def test_empty_pull_request(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, router = github
    router.get(FILES_URL).mock(return_value=httpx.Response(200, json=[]))
    assert fetch_pr_files(app, 42, REPO, 7) == []


def test_github_error_is_raised(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, router = github
    router.get(FILES_URL).mock(return_value=httpx.Response(404, json={"message": "Not Found"}))
    with pytest.raises(httpx.HTTPStatusError):
        fetch_pr_files(app, 42, REPO, 7)


def test_warns_when_github_file_cap_reached(
    github: tuple[GitHubApp, respx.MockRouter], caplog: pytest.LogCaptureFixture
) -> None:
    app, router = github
    one = fixture("pr_files_page1.json")[0]
    router.get(FILES_URL).mock(return_value=httpx.Response(200, json=[one] * MAX_FILES))
    assert len(fetch_pr_files(app, 42, REPO, 7)) == MAX_FILES
    assert caplog.records[-1].levelno == logging.WARNING
    assert "GitHub lists only the first 3000" in caplog.text


def test_unmocked_request_never_reaches_github(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, _ = github  # no route for the files URL: respx must refuse instead of calling out
    with pytest.raises(respx.models.AllMockedAssertionError):
        fetch_pr_files(app, 42, REPO, 7)


# --- full file contents (P2-06) ---------------------------------------------------------------

SHA = "6dcb09b5b57875f334f61aebed695e2e4193db5e"
CONTENTS = f"{API_URL}/repos/{REPO}/contents"


def changed(name: str, status: str = "modified") -> ChangedFile:
    return ChangedFile(name, status, 1, 0, "@@ -1 +1 @@\n-a\n+b")


def file_json(text: bytes, **extra: Any) -> dict[str, Any]:
    body = {"type": "file", "encoding": "base64", "size": len(text)}
    return body | {"content": base64.b64encode(text).decode()} | extra


def test_contents_fetched_only_for_analyzed_types(
    github: tuple[GitHubApp, respx.MockRouter],
) -> None:
    app, router = github
    workflow = router.get(f"{CONTENTS}/.github/workflows/ci.yml").mock(
        return_value=httpx.Response(200, json=file_json(b"on: push\n"))
    )
    router.get(f"{CONTENTS}/infra/main.tf").mock(
        return_value=httpx.Response(200, json=file_json(b'resource "x" "y" {}\n'))
    )
    files = [
        changed(".github/workflows/ci.yml"),
        changed("infra/main.tf", "added"),
        changed("README.md"),  # no whole-file analyzer: not fetched
        changed("docs/diagram.png", "added"),  # not an analyzed type
        changed("Dockerfile", "removed"),  # nothing at head to fetch
    ]
    contents = fetch_contents(app, 42, REPO, SHA, files)
    assert contents == {
        ".github/workflows/ci.yml": "on: push\n",
        "infra/main.tf": 'resource "x" "y" {}\n',
    }
    assert workflow.calls[0].request.url.params["ref"] == SHA
    assert workflow.calls[0].request.headers["Authorization"] == "Bearer ghs_test"


def test_path_is_url_encoded(github: tuple[GitHubApp, respx.MockRouter]) -> None:
    app, router = github
    route = router.get(f"{CONTENTS}/my%20app/main%23v2.py").mock(
        return_value=httpx.Response(200, json=file_json(b"x = 1\n"))
    )
    assert fetch_contents(app, 42, REPO, SHA, [changed("my app/main#v2.py")]) == {
        "my app/main#v2.py": "x = 1\n"
    }
    assert route.call_count == 1


@pytest.mark.parametrize(
    "body",
    [
        file_json(b"x = '\x00\x01'\n"),  # NUL byte: binary
        file_json(b"\xff\xfe broken utf-8"),
        file_json(b"", size=MAX_CONTENT_BYTES + 1),  # over our cap
        {"type": "file", "encoding": "none", "size": 2_000_000, "content": ""},  # over 1 MB
        file_json(b"target.py", type="symlink"),
        [{"type": "file", "name": "a.py"}],  # a directory listing
        {"type": "file", "encoding": "base64", "size": 4, "content": "!!not base64!!"},
    ],
)
def test_unusable_content_skipped(github: tuple[GitHubApp, respx.MockRouter], body: Any) -> None:
    app, router = github
    router.get(f"{CONTENTS}/app.py").mock(return_value=httpx.Response(200, json=body))
    assert fetch_contents(app, 42, REPO, SHA, [changed("app.py")]) == {}


def test_review_job_fetches_files_and_contents(
    github: tuple[GitHubApp, respx.MockRouter],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from redline import worker

    app, router = github
    monkeypatch.setattr(worker, "github", lambda: app)
    router.get(FILES_URL).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "filename": ".github/workflows/ci.yml",
                    "status": "added",
                    "additions": 1,
                    "deletions": 0,
                    "patch": "@@ -0,0 +1 @@\n+on: push",
                },
                {"filename": "logo.png", "status": "added", "additions": 0, "deletions": 0},
            ],
        )
    )
    router.get(f"{CONTENTS}/.github/workflows/ci.yml").mock(
        return_value=httpx.Response(200, json=file_json(b"on: push\n"))
    )
    config = router.get(f"{CONTENTS}/.redline.yml", params={"ref": "base"}).mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    caplog.set_level(logging.INFO, logger="redline.worker")
    worker.review(
        {"installation_id": 42, "repo": REPO, "pr_number": 7, "head_sha": SHA, "base_sha": "base"}
    )
    assert "review fetched 2 files (1 without patch, 1 full texts)" in caplog.text
    assert config.called  # settings come from the base commit, not the pull request
    # GHA007 (no permissions block, low) on the one added line; balanced shows low.
    assert "review found 1 findings (0 ignored files) config=defaults preset=balanced" in (
        caplog.text
    )
