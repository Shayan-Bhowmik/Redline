"""Print release notes for a public repository from its merged pull requests (P8-09, FR-34).

uv run python scripts/release_notes.py --since 2026-12-19
uv run python scripts/release_notes.py --since 2026-12-01 --until 2026-12-15 --repo owner/name

Pull requests merged between --since and --until (UTC days, both included; --until defaults to
today) are grouped by label, else by title prefix (`feat:`, `fix(api):`, `chore/...`), else
under Other. Reads GitHub's public API without credentials (60 requests an hour), so only
public repositories work.
"""

import argparse
import re
import sys
from collections.abc import Iterable, Iterator
from datetime import UTC, date, datetime
from typing import Any

import httpx

REPO = "Shayan-Bhowmik/Redline"
GROUPS = ["Features", "Fixes", "Docs", "Chores", "Other"]
KINDS = {
    "Features": {"feat", "feature", "enhancement"},
    "Fixes": {"fix", "bug", "bugfix", "hotfix", "security"},
    "Docs": {"docs", "doc", "documentation"},
    "Chores": {
        "chore", "ci", "build", "refactor", "test", "tests", "perf", "style", "deps",
        "dependencies", "revert",
    },
}  # fmt: skip
GROUP_OF = {kind: group for group, kinds in KINDS.items() for kind in kinds}
# `type(scope)!: text` (conventional commits) or a branch name used as title, `type/text`.
PREFIX = re.compile(r"^(?P<kind>[A-Za-z]+)(?:\((?P<scope>[^)]*)\))?!?:\s*(?P<text>.+)$")
BRANCH = re.compile(r"^(?P<kind>[A-Za-z]+)/(?P<text>.+)$")


def classify(title: str, labels: Iterable[str]) -> tuple[str, str]:
    """(group, cleaned title). A known label wins over the title prefix."""
    group = next((GROUP_OF[name.lower()] for name in labels if name.lower() in GROUP_OF), None)
    text = title.strip()
    match = PREFIX.match(text) or BRANCH.match(text)
    if match and match["kind"].lower() in GROUP_OF:
        group = group or GROUP_OF[match["kind"].lower()]
        scope = match.groupdict().get("scope")
        text = match["text"].strip()
        text = text[0].upper() + text[1:]
        if scope:
            text = f"**{scope}:** {text}"
    return group or "Other", text


def render(pulls: Iterable[dict[str, Any]], since: date, until: date) -> str:
    """Markdown notes: one section per non-empty group, newest pull request first."""
    grouped: dict[str, list[str]] = {group: [] for group in GROUPS}
    for pull in pulls:
        group, text = classify(pull["title"], [label["name"] for label in pull["labels"]])
        grouped[group].append(f"- {text} (#{pull['number']})")
    lines = [f"## Release notes: {since} to {until}", ""]
    for group in GROUPS:
        if grouped[group]:
            lines += [f"### {group}", "", *grouped[group], ""]
    if len(lines) == 2:
        lines += ["No pull requests were merged in this period.", ""]
    return "\n".join(lines)


def merged_between(
    http: httpx.Client, repo: str, since: date, until: date
) -> Iterator[dict[str, Any]]:
    """Merged pull requests whose UTC merge day is in [since, until], newest update first."""
    url: str | None = f"/repos/{repo}/pulls"
    params: dict[str, str | int] | None = {
        "state": "closed", "sort": "updated", "direction": "desc", "per_page": 100,
    }  # fmt: skip
    while url:
        response = http.get(url, params=params)
        response.raise_for_status()
        for pull in response.json():
            # Merging updates a pull request, so once updates are older than `since`, so are merges.
            if _day(pull["updated_at"]) < since:
                return
            if pull["merged_at"] and since <= _day(pull["merged_at"]) <= until:
                yield pull
        url = response.links.get("next", {}).get("url")
        params = None  # the "next" URL already carries them


def _day(timestamp: str) -> date:
    return datetime.fromisoformat(timestamp).astimezone(UTC).date()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    parser.add_argument("--until", type=date.fromisoformat, default=datetime.now(UTC).date())
    parser.add_argument("--repo", default=REPO, help=f"owner/name, default {REPO}")
    args = parser.parse_args()
    if args.until < args.since:
        parser.error("--until is before --since")
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    with httpx.Client(base_url="https://api.github.com", headers=headers, timeout=30) as http:
        pulls = list(merged_between(http, args.repo, args.since, args.until))
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # titles may hold "…"
    print(render(pulls, args.since, args.until))
    return 0


if __name__ == "__main__":
    sys.exit(main())
