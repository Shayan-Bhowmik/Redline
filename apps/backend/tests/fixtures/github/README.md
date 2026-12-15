# GitHub API fixtures

`pr_files_page1.json` and `pr_files_page2.json` are one 125-file pull request split into two pages of `GET /repos/{owner}/{repo}/pulls/{n}/files` at `per_page=100`.

They are built from GitHub's documented "Diff Entry" schema (REST docs, read 2026-12-14), not captured from live traffic: every field GitHub marks as required is present, and `patch` is left out where GitHub omits it (a binary file, a diff too large to show, a pure rename). P3-06 adds fixtures recorded from real sandbox pull requests.

`pr_review.json` (P3-01) is one pull request as the review pipeline reads it: `files` is the `GET .../pulls/{n}/files` response (a modified workflow with lines deleted above the change, a new Terraform file, a renamed and changed Dockerfile, a Python file with CRLF endings and "\ No newline at end of file" markers, a removed file and a binary file with no patch); `contents` holds each file's text at the head commit, which the test serves as `GET .../contents/{path}` responses. Patches were produced by a unified diff of the before and after texts (GitHub's format, without the `---`/`+++` header), the CRLF patch written by hand. Built from the documented schema like the files above, not recorded live.

Nothing here is secret: repository and file names only.
