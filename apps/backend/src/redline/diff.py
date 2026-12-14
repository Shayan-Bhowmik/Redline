"""Parse GitHub's per-file unified diff (`patch`) into hunks and line numbers.

GitHub anchors a review comment with path + line + side: RIGHT for added or unchanged lines
(new-file numbers), LEFT for deleted lines (old-file numbers).
"""

import re
from dataclasses import dataclass
from typing import Literal

HUNK_HEADER = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
NO_NEWLINE = "\\"  # "\ No newline at end of file" marks the line above; it is not a line itself

Kind = Literal["add", "delete", "context"]
PREFIXES: dict[str, Kind] = {"+": "add", "-": "delete", " ": "context"}


class DiffError(ValueError):
    """The patch is malformed. Messages never quote patch content."""


@dataclass(frozen=True)
class DiffLine:
    kind: Kind
    old_line: int | None  # None for added lines
    new_line: int | None  # None for deleted lines
    text: str  # without the +/-/space prefix and without a CRLF's "\r"


@dataclass(frozen=True)
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: tuple[DiffLine, ...]


@dataclass(frozen=True)
class FileDiff:
    hunks: tuple[Hunk, ...]
    added: frozenset[int]  # new-file lines that are new or changed
    changed: frozenset[int]  # the subset of `added` that replaces deleted lines
    deleted: frozenset[int]  # old-file lines removed (comment side LEFT)
    commentable: frozenset[int]  # new-file lines a comment can anchor to (side RIGHT)


def parse_patch(patch: str | None) -> FileDiff:
    """Parse one file's patch. None (binary, oversized, pure rename) gives an empty diff."""
    # split("\n"), not splitlines(): file text may contain \r, \x0c or  , which are not
    # line breaks in a diff.
    rows = patch.split("\n") if patch else []
    hunks: list[Hunk] = []
    i = 0
    while i < len(rows):
        if rows[i] == "" and all(r == "" for r in rows[i:]):
            break  # trailing newline(s) after the last hunk
        header = HUNK_HEADER.match(rows[i])
        if not header:
            raise DiffError(f"expected a hunk header at patch line {i + 1}")
        hunk, i = _parse_hunk(rows, i + 1, header)
        hunks.append(hunk)
    return _summarize(tuple(hunks))


def _parse_hunk(rows: list[str], i: int, header: re.Match[str]) -> tuple[Hunk, int]:
    old_start, new_start = int(header[1]), int(header[3])
    old_count = int(header[2]) if header[2] is not None else 1
    new_count = int(header[4]) if header[4] is not None else 1
    old_no, new_no = old_start, new_start
    old_left, new_left = old_count, new_count
    lines: list[DiffLine] = []
    while old_left or new_left:
        if i >= len(rows):
            raise DiffError("patch ended inside a hunk")
        row = rows[i]
        i += 1
        if row.startswith(NO_NEWLINE):
            continue
        if row and row[0] not in PREFIXES:
            raise DiffError(f"unexpected line prefix at patch line {i}")
        # An empty row is a context line whose leading space was stripped.
        kind = PREFIXES[row[0]] if row else "context"
        text = row[1:].removesuffix("\r")
        if kind == "add":
            new_left -= 1
            lines.append(DiffLine(kind, None, new_no, text))
            new_no += 1
        elif kind == "delete":
            old_left -= 1
            lines.append(DiffLine(kind, old_no, None, text))
            old_no += 1
        else:
            old_left, new_left = old_left - 1, new_left - 1
            lines.append(DiffLine(kind, old_no, new_no, text))
            old_no, new_no = old_no + 1, new_no + 1
        if old_left < 0 or new_left < 0:
            raise DiffError("hunk has more lines than its header says")
    while i < len(rows) and rows[i].startswith(NO_NEWLINE):
        i += 1
    return Hunk(old_start, old_count, new_start, new_count, tuple(lines)), i


def _summarize(hunks: tuple[Hunk, ...]) -> FileDiff:
    added: set[int] = set()
    changed: set[int] = set()
    deleted: set[int] = set()
    context: set[int] = set()
    for hunk in hunks:
        pending_deletes = 0  # deletions not yet paired with an addition
        for line in hunk.lines:
            if line.kind == "delete" and line.old_line is not None:
                deleted.add(line.old_line)
                pending_deletes += 1
            elif line.kind == "add" and line.new_line is not None:
                added.add(line.new_line)
                if pending_deletes:
                    changed.add(line.new_line)
                    pending_deletes -= 1
            elif line.new_line is not None:
                context.add(line.new_line)
                pending_deletes = 0
    return FileDiff(
        hunks,
        frozenset(added),
        frozenset(changed),
        frozenset(deleted),
        frozenset(added | context),
    )
