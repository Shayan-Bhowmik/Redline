# GitHub API fixtures

`pr_files_page1.json` and `pr_files_page2.json` are one 125-file pull request split into two pages of `GET /repos/{owner}/{repo}/pulls/{n}/files` at `per_page=100`.

They are built from GitHub's documented "Diff Entry" schema (REST docs, read 2026-12-14), not captured from live traffic: every field GitHub marks as required is present, and `patch` is left out where GitHub omits it (a binary file, a diff too large to show, a pure rename). P3-06 adds fixtures recorded from real sandbox pull requests.

Nothing here is secret: repository and file names only.
