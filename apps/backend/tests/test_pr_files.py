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
from redline.pr_files import MAX_FILES, ChangedFile, fetch_pr_files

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
