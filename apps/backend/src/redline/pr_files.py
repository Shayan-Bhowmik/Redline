import base64
import binascii
import logging
from dataclasses import dataclass
from urllib.parse import quote

from redline.github_app import GitHubApp
from redline.rules import file_type

logger = logging.getLogger("redline.github")

# GitHub's pull request files endpoint returns at most this many files, whatever the PR size.
MAX_FILES = 3000
# Analyzers parse whole files only up to this size; GitHub inlines content up to 1 MB.
MAX_CONTENT_BYTES = 512_000


@dataclass(frozen=True)
class ChangedFile:
    filename: str
    status: str  # added, removed, modified, renamed, copied, changed or unchanged
    additions: int
    deletions: int
    # None when GitHub sends no patch: binary files, diffs too large to show, pure renames.
    patch: str | None
    previous_filename: str | None = None


def fetch_pr_files(
    app: GitHubApp, installation_id: int, repo_full_name: str, pr_number: int
) -> list[ChangedFile]:
    """Every changed file of a pull request, following pagination."""
    token = app.installation_token(installation_id)
    raw = app.get_all(f"/repos/{repo_full_name}/pulls/{pr_number}/files", token)
    if len(raw) >= MAX_FILES:
        logger.warning(
            "pull request has %d+ files; GitHub lists only the first %d repo=%s pr=%d",
            MAX_FILES,
            MAX_FILES,
            repo_full_name,
            pr_number,
        )
    return [
        ChangedFile(
            filename=f["filename"],
            status=f["status"],
            additions=f["additions"],
            deletions=f["deletions"],
            patch=f.get("patch"),
            previous_filename=f.get("previous_filename"),
        )
        for f in raw
    ]


def fetch_contents(
    app: GitHubApp, installation_id: int, repo_full_name: str, ref: str, files: list[ChangedFile]
) -> dict[str, str]:
    """Full text at `ref` of each changed file an analyzer parses as a whole.

    Skips removed files, file types no analyzer parses, and anything binary, too large or not
    a regular file; those files are still analyzed from their patch where possible.
    """
    token = app.installation_token(installation_id)
    contents: dict[str, str] = {}
    for changed in files:
        if changed.status == "removed" or file_type(changed.filename) is None:
            continue
        data = app.get(
            f"/repos/{repo_full_name}/contents/{quote(changed.filename, safe='/')}",
            token,
            params={"ref": ref},
        )
        text = decode_file(data)
        if text is None:
            logger.info("no full text for %s (binary, too large or not a file)", changed.filename)
        else:
            contents[changed.filename] = text
    return contents


def decode_file(data: object) -> str | None:
    if not isinstance(data, dict) or data.get("type") != "file":
        return None  # a directory listing, symlink or submodule
    if data.get("encoding") != "base64" or data.get("size", 0) > MAX_CONTENT_BYTES:
        return None  # over 1 MB GitHub sends encoding "none" and no content
    try:
        raw = base64.b64decode(data.get("content", ""))
        text = raw.decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None
    return None if "\x00" in text else text
