"""P8-09: release notes group merged pull requests into features, fixes, docs and chores."""

import importlib.util
from datetime import date
from pathlib import Path
from typing import Any

import httpx

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release_notes.py"
spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
assert spec and spec.loader
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)


def pull(
    number: int, title: str, merged: str | None, labels: tuple[str, ...] = ()
) -> dict[str, Any]:
    updated = merged or "2026-12-20T09:00:00Z"
    return {
        "number": number,
        "title": title,
        "merged_at": merged,
        "updated_at": updated,
        "labels": [{"name": name} for name in labels],
    }


# A sample release: real Redline titles plus the kinds this repository has not used yet.
SAMPLE = [
    pull(87, "feat: one-command local stack and redeploy guide (P8-07)", "2026-12-20T08:00:00Z"),
    pull(86, "feat(dashboard): static demo page (P8-06)", "2026-12-20T07:00:00Z"),
    pull(85, "fix(api): reject an empty cursor", "2026-12-19T22:00:00Z"),
    pull(84, "Handle a missing summary", "2026-12-19T21:00:00Z", ("bug",)),
    pull(83, "docs: record owner-confirmed settings (P8-03)", "2026-12-19T20:00:00Z"),
    pull(82, "ci: pin cosign", "2026-12-19T19:00:00Z"),
    pull(81, "Bump httpx from 0.28 to 0.29", "2026-12-19T18:00:00Z", ("dependencies",)),
    pull(80, "Chore/p7 08 dogfooding", "2026-12-19T17:00:00Z"),
    pull(79, "Tidy the landing copy", "2026-12-19T16:00:00Z"),
]


def test_sample_release_is_grouped() -> None:
    text = notes.render(SAMPLE, date(2026, 12, 19), date(2026, 12, 20))
    assert text == "\n".join(
        [
            "## Release notes: 2026-12-19 to 2026-12-20",
            "",
            "### Features",
            "",
            "- One-command local stack and redeploy guide (P8-07) (#87)",
            "- **dashboard:** Static demo page (P8-06) (#86)",
            "",
            "### Fixes",
            "",
            "- **api:** Reject an empty cursor (#85)",
            "- Handle a missing summary (#84)",
            "",
            "### Docs",
            "",
            "- Record owner-confirmed settings (P8-03) (#83)",
            "",
            "### Chores",
            "",
            "- Pin cosign (#82)",
            "- Bump httpx from 0.28 to 0.29 (#81)",
            "- P7 08 dogfooding (#80)",
            "",
            "### Other",
            "",
            "- Tidy the landing copy (#79)",
            "",
        ]
    )


def test_label_wins_and_unknown_prefix_is_kept() -> None:
    assert notes.classify("feat: add x", ["bug"]) == ("Fixes", "Add x")
    assert notes.classify("wip: add x", []) == ("Other", "wip: add x")
    assert notes.classify("feat!: drop y", []) == ("Features", "Drop y")


def test_empty_release() -> None:
    assert "No pull requests were merged" in notes.render([], date(2026, 1, 1), date(2026, 1, 2))


def test_fetch_pages_filters_by_merge_day_and_stops_early() -> None:
    pages = {
        1: [
            pull(5, "feat: late", "2026-12-21T01:00:00Z"),  # after --until
            pull(4, "feat: in range", "2026-12-20T23:59:00+00:00"),
            pull(3, "closed, not merged", None),
        ],
        2: [
            pull(2, "fix: in range", "2026-12-19T00:00:00Z"),
            pull(1, "feat: too old", "2026-12-18T23:00:00Z"),  # stops here
        ],
        3: [pull(0, "never fetched", "2026-12-01T00:00:00Z")],
    }
    asked: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", 1))
        asked.append(page)
        link = f'<https://api.github.com/repos/o/r/pulls?page={page + 1}>; rel="next"'
        return httpx.Response(200, json=pages[page], headers={"Link": link})

    with httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    ) as http:
        found = list(notes.merged_between(http, "o/r", date(2026, 12, 19), date(2026, 12, 20)))
    assert [p["number"] for p in found] == [4, 2]
    assert asked == [1, 2]
