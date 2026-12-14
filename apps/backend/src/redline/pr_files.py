import logging
from dataclasses import dataclass

from redline.github_app import GitHubApp

logger = logging.getLogger("redline.github")

# GitHub's pull request files endpoint returns at most this many files, whatever the PR size.
MAX_FILES = 3000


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
