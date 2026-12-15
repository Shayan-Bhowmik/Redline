"""Record a pull request Redline has reviewed, so tests/test_e2e.py can replay it offline.

Run from apps/backend after Redline's review appears on the pull request:
  uv run --env-file ../../.env python scripts/record_e2e.py --pr 5
Writes tests/fixtures/e2e/<owner>-<repo>-pr<N>.json: the GitHub responses the worker reads and
the review Redline posted. Only the fields Redline uses are kept, so no token, URL or account
detail is ever written.
"""

import argparse
import json
from pathlib import Path
from typing import Any

import httpx

from redline.config import fetch_config
from redline.github_app import GitHubApp, make_http
from redline.pr_files import fetch_contents, fetch_pr_files
from redline.review import select_files
from redline.worker import own_bot

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "e2e"
# File entries (pulls/N/files), file contents (contents/PATH) and GitHub's error message.
KEEP = {"filename", "status", "additions", "deletions", "patch", "previous_filename"}
KEEP |= {"type", "encoding", "size", "content", "message"}


def strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k in KEEP}
    if isinstance(value, list):
        return [strip(v) for v in value]
    return value


def record(app: GitHubApp, http: httpx.Client, repo: str, pr: int) -> dict[str, Any]:
    installation = app.get(f"/repos/{repo}/installation", app.app_jwt())["id"]
    token = app.installation_token(installation)
    pull = app.get(f"/repos/{repo}/pulls/{pr}", token)
    head, base, bot = pull["head"]["sha"], pull["base"]["sha"], own_bot()
    reviews = app.get_all(f"/repos/{repo}/pulls/{pr}/reviews", token)
    ours = [r for r in reviews if r["user"]["login"] == bot]
    # The replay is a first review, so a re-reviewed pull request would not match.
    if len(ours) != 1 or ours[0]["commit_id"] != head:
        raise SystemExit(f"need exactly one {bot} review, on head {head[:7]}; found {len(ours)}")
    # The review's own comment list has no `line`; the pull request's list has it.
    comments = [c for c in app.get_all(f"/repos/{repo}/pulls/{pr}/comments", token)
                if c["pull_request_review_id"] == ours[0]["id"]]  # fmt: skip

    responses: dict[str, Any] = {}

    def keep(response: httpx.Response) -> None:
        if response.request.method == "GET":
            response.read()
            responses[response.request.url.raw_path.decode()] = {
                "status": response.status_code,
                "link": response.headers.get("link"),
                "json": strip(response.json()),
            }

    # The same reads as worker.review, in the same order.
    http.event_hooks["response"] = [keep]
    files = fetch_pr_files(app, installation, repo, pr)
    config = fetch_config(app, installation, repo, base)
    analyzed, _ = select_files(files, config)
    fetch_contents(app, installation, repo, head, analyzed)
    http.event_hooks["response"] = []

    return {
        "repo": repo,
        "pr": pr,
        "head_sha": head,
        "base_sha": base,
        "responses": responses,
        "review": {
            "body": ours[0]["body"],
            "comments": sorted(
                ({k: c[k] for k in ("path", "line", "side", "body")} for c in comments),
                key=lambda c: (c["path"], c["line"], c["body"]),
            ),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default="Shayan-Bhowmik/redline-sandbox")
    parser.add_argument("--pr", type=int, required=True)
    args = parser.parse_args()
    with make_http() as http:
        recording = record(GitHubApp.from_env(http), http, args.repo, args.pr)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{args.repo.replace('/', '-')}-pr{args.pr}.json"
    path.write_text(json.dumps(recording, indent=2) + "\n", encoding="utf-8")
    comments = len(recording["review"]["comments"])
    print(f"saved {path.name}: {len(recording['responses'])} responses, {comments} comments")


if __name__ == "__main__":
    main()
