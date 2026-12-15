"""The review summary: counts by severity, rules, unplaced findings, skipped files, settings.

GitHub rejects a body over 65,536 characters ("body is too long", seen in many reports; the
REST docs state no limit). The summary stays under MAX_BYTES of UTF-8, which is fewer
characters than that whether GitHub counts characters or bytes; long lists are cut first.
"""

from collections import Counter
from collections.abc import Sequence

from redline.analysis import Finding
from redline.config import BOTH, CONFIG_PATH, DASHBOARD, ActiveConfig
from redline.rules import Severity

MAX_BYTES = 60_000
LIST_BUDGET = 40_000  # bytes for the two long lists together
MAX_VALUE = 300  # characters of one path, pattern or tag; settings come from the repository


def code(text: str) -> str:
    """Inline code that survives backticks, line breaks and very long values."""
    text = " ".join(text.splitlines())
    if len(text) > MAX_VALUE:
        text = text[: MAX_VALUE - 1] + "…"
    fence = "``" if "`" in text else "`"
    pad = " " if fence == "``" else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def render(
    findings: list[Finding],
    inline: int,
    listed: list[Finding],
    skipped: list[tuple[str, str]],
    config: ActiveConfig,
    rejected: bool = False,
    commented: int = 0,
    fixed: Sequence[tuple[str, str]] = (),
    hidden: int = 0,
) -> str:
    """Markdown body of the review. `findings` is every finding; `listed` those not inline."""
    parts = ["## Redline review", ""]
    if config.problems:
        problems = _bounded([f"- {p[:MAX_VALUE]}" for p in config.problems], 2_000, "problem(s)")
        what = (
            "The dashboard settings are"
            if config.source == DASHBOARD
            else f"{code(CONFIG_PATH)} is"
        )
        parts += [
            "> [!WARNING]",
            f"> {what} invalid, so the default settings were used:",
            *[f"> {problem}" for problem in problems],
            "",
        ]
    if findings:
        parts += [
            f"**{len(findings)} issue(s)** on the changed lines: {inline} as "
            + ("new inline comments, " if commented else "inline comments, ")
            + (f"{commented} already commented, " if commented else "")
            + f"{len(listed)} listed below.",
            "",
            *_counts(findings),
        ]
        if hidden:
            parts += [
                "",
                f"Only the {len(findings) - hidden} most severe are shown; {hidden} more were "
                "found. Fix these first, or raise the minimum severity in the settings.",
            ]
    else:
        parts.append("No issues found on the changed lines.")
    if rejected:
        parts += ["", "GitHub could not place the inline comments on this diff, so all are listed."]
    budget = LIST_BUDGET // max(1, sum(map(bool, (listed, skipped, fixed))))
    if fixed:
        parts += ["", f"### Fixed since the last review ({len(fixed)})", ""]
        parts += _bounded(
            [f"- **{rule}** in {code(path)}" for rule, path in fixed], budget, "fix(es)"
        )
    if listed:
        parts += ["", "### Not shown inline", ""]
        parts += _bounded(
            [
                f"- **{f.rule_id}** ({f.severity}) {code(f'{f.path}:{f.line}')}: {f.message}"
                for f in listed
            ],
            budget,
            "finding(s)",
        )
    if skipped:
        parts += ["", f"<details><summary>Skipped files ({len(skipped)})</summary>", ""]
        parts += _bounded(
            [f"- {code(path)}: {reason}" for path, reason in skipped], budget, "file(s)"
        )
        parts += ["", "</details>"]
    parts += ["", *_settings(config)]
    body = "\n".join(parts)
    if len(body.encode()) > MAX_BYTES:  # not reachable with the caps above; never post an error
        return (
            f"## Redline review\n\n**{len(findings)} issue(s)**; the summary was too long to show."
        )
    return body


def _counts(findings: list[Finding]) -> list[str]:
    by_severity = Counter(f.severity for f in findings)
    by_rule = Counter((f.rule_id, f.severity) for f in findings)
    rows = ["| Severity | Issues |", "|---|---:|"]
    rows += [f"| {s.value.title()} | {by_severity[s]} |" for s in Severity if by_severity[s]]
    order = sorted(by_rule, key=lambda key: (-key[1].rank, key[0]))  # most severe first
    rules = ", ".join(f"{code(rule)} × {by_rule[rule, severity]}" for rule, severity in order)
    return [*rows, "", f"**Rules triggered:** {rules}"]


def _bounded(items: list[str], budget: int, noun: str) -> list[str]:
    """As many items as fit in `budget` bytes, then a line saying how many were left out."""
    kept: list[str] = []
    used = 0
    for item in items:
        size = len(item.encode()) + 1
        if used + size > budget:
            return [*kept, f"- … and {len(items) - len(kept)} more {noun}"]
        kept.append(item)
        used += size
    return kept


def _settings(config: ActiveConfig) -> list[str]:
    repo = config.config
    source = {
        "defaults": "built-in defaults",
        DASHBOARD: "dashboard settings",
        CONFIG_PATH: f"{code(CONFIG_PATH)} on the base branch",
        BOTH: f"{code(CONFIG_PATH)} on the base branch, over dashboard settings",
    }[config.source]
    if config.problems:
        broken = "dashboard settings were" if config.source == DASHBOARD else "file was"
        source = f"built-in defaults (the {broken} invalid)"
    lines = [
        "<details><summary>Settings used</summary>",
        "",
        f"- Source: {source}",
        f"- Preset: {code(repo.preset)}, showing {repo.severity.value} severity and above",
    ]
    if repo.rules:
        changes = ", ".join(
            f"{code(r)} {'on' if on else 'off'}" for r, on in sorted(repo.rules.items())
        )
        lines.append(f"- Rules changed: {changes}")
    if repo.ignore:
        lines.append(f"- Ignored paths: {_few(repo.ignore)}")
    if repo.required_tags:
        lines.append(f"- Required tags: {_few(sorted(repo.required_tags))}")
    return [*lines, "", "</details>"]


def _few(values: Sequence[str], limit: int = 20) -> str:
    shown = ", ".join(code(v) for v in values[:limit])
    return f"{shown} and {len(values) - limit} more" if len(values) > limit else shown
