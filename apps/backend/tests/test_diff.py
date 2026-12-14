import difflib
import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from redline.diff import DiffError, DiffLine, FileDiff, parse_patch

FIXTURES = Path(__file__).parent / "fixtures" / "github"


def new_lines(diff: FileDiff) -> dict[int, str]:
    return {
        line.new_line: line.text
        for hunk in diff.hunks
        for line in hunk.lines
        if line.new_line is not None
    }


# --- fixtures: each case the ticket names -------------------------------------------------


def test_multiple_hunks() -> None:
    patch = (
        "@@ -1,4 +1,5 @@ terraform {\n"
        " a\n"
        "-b\n"
        "+B\n"
        "+b2\n"
        " c\n"
        " d\n"
        '@@ -20,3 +21,2 @@ resource "x" "y" {\n'
        " t\n"
        "-u\n"
        " v"
    )
    diff = parse_patch(patch)
    assert [(h.old_start, h.old_count, h.new_start, h.new_count) for h in diff.hunks] == [
        (1, 4, 1, 5),
        (20, 3, 21, 2),
    ]
    assert diff.added == {2, 3}
    assert diff.changed == {2}  # B replaces b; b2 is a pure addition
    assert diff.deleted == {2, 21}
    assert diff.commentable == {1, 2, 3, 4, 5, 21, 22}
    assert new_lines(diff)[22] == "v"


def test_new_file() -> None:
    diff = parse_patch("@@ -0,0 +1,3 @@\n+one\n+two\n+three")
    assert diff.added == diff.commentable == {1, 2, 3}
    assert diff.changed == diff.deleted == frozenset()


def test_deleted_file_has_no_new_lines() -> None:
    patch = "@@ -1,2 +0,0 @@\n-FROM python:latest\n-RUN pip install -r requirements.txt"
    diff = parse_patch(patch)
    assert diff.deleted == {1, 2}
    assert diff.added == diff.commentable == frozenset()


def test_pure_rename_or_binary_has_no_patch() -> None:
    assert parse_patch(None) == FileDiff((), frozenset(), frozenset(), frozenset(), frozenset())


def test_rename_with_edits_uses_new_file_numbers() -> None:
    # GitHub sends the patch under the new filename; numbers refer to the renamed file.
    diff = parse_patch('@@ -10,3 +10,3 @@ module "net" {\n   a = 1\n-  b = 2\n+  b = 3\n   c = 4')
    assert diff.changed == {11}
    assert new_lines(diff)[11] == "  b = 3"


@pytest.mark.parametrize(
    "patch",
    [
        "@@ -1 +1 @@\n-old\n\\ No newline at end of file\n+new\n\\ No newline at end of file",
        "@@ -1 +1 @@\n-old\n+new\n\\ No newline at end of file",
        "@@ -1 +1 @@\n-old\n\\ No newline at end of file\n+new\n",
    ],
)
def test_no_newline_markers_are_not_lines(patch: str) -> None:
    diff = parse_patch(patch)
    assert [ln.text for h in diff.hunks for ln in h.lines] == ["old", "new"]
    assert diff.changed == {1}


def test_crlf_file() -> None:
    patch = "@@ -1,2 +1,2 @@\r\n line one\r\n-two\r\n+TWO\r\n\\ No newline at end of file\r\n"
    diff = parse_patch(patch)
    assert diff.hunks[0].lines == (
        DiffLine("context", 1, 1, "line one"),
        DiffLine("delete", 2, None, "two"),
        DiffLine("add", None, 2, "TWO"),
    )


def test_unicode_line_separators_are_not_line_breaks() -> None:
    diff = parse_patch("@@ -0,0 +1,2 @@\n+a b\x0cc\r\n+d")
    assert new_lines(diff) == {1: "a b\x0cc", 2: "d"}


def test_context_line_with_stripped_space() -> None:
    diff = parse_patch("@@ -1,3 +1,3 @@\n a\n\n-b\n+B")
    assert new_lines(diff) == {1: "a", 2: "", 3: "B"}


@pytest.mark.parametrize(
    "patch",
    [
        "not a diff",
        "@@ -1,2 +1,2 @@\n a",  # ends early
        "@@ -1 +1 @@\n a\n b",  # more lines than the header
        "@@ -1 +1 @@\n*weird",
        "@@ -1 +1 @@\n a\ngarbage between hunks",
    ],
)
def test_malformed_patch_raises_without_quoting_content(patch: str) -> None:
    with pytest.raises(DiffError) as error:
        parse_patch(patch)
    assert "weird" not in str(error.value) and "garbage" not in str(error.value)


def test_every_recorded_fixture_patch_parses() -> None:
    files = [
        f
        for page in ("pr_files_page1.json", "pr_files_page2.json")
        for f in json.loads((FIXTURES / page).read_text("utf-8"))
    ]
    diffs = {f["filename"]: parse_patch(f.get("patch")) for f in files}
    assert len(diffs) == 125
    assert all(len(diffs[f"infra/modules/m{i:03d}/main.tf"].added) == 3 for i in range(120))
    workflow = diffs[".github/workflows/ci.yml"]
    assert workflow.changed == {11}
    assert new_lines(workflow)[11] == "      - uses: actions/checkout@main"


# --- properties: compare with Python's own difflib -----------------------------------------

LINE = st.text(alphabet="ab \t \x0c", max_size=3)
FILE = st.lists(LINE, max_size=25)


def make_patch(old: list[str], new: list[str], context: int, crlf: bool) -> str:
    rows = list(difflib.unified_diff(old, new, n=context, lineterm=""))[2:]  # drop ---/+++
    end = "\r" if crlf else ""
    return "\n".join(r if r.startswith("@@") else r + end for r in rows)


@settings(max_examples=400, deadline=None)
@given(old=FILE, new=FILE, context=st.integers(0, 3), crlf=st.booleans())
def test_diff_lines_match_both_files(
    old: list[str], new: list[str], context: int, crlf: bool
) -> None:
    diff = parse_patch(make_patch(old, new, context, crlf))
    for hunk in diff.hunks:
        for line in hunk.lines:
            if line.new_line is not None:
                assert line.text == new[line.new_line - 1]
            if line.old_line is not None:
                assert line.text == old[line.old_line - 1]


@settings(max_examples=400, deadline=None)
@given(old=FILE, new=FILE, context=st.integers(0, 3))
def test_applying_hunks_to_old_rebuilds_new(old: list[str], new: list[str], context: int) -> None:
    diff = parse_patch(make_patch(old, new, context, crlf=False))
    rebuilt: list[str] = []
    old_pos = 0  # next old line (0-based) not yet copied
    for hunk in diff.hunks:
        first_old = next((ln.old_line for ln in hunk.lines if ln.old_line is not None), None)
        stop = first_old - 1 if first_old is not None else hunk.old_start
        rebuilt += old[old_pos:stop]
        old_pos = stop
        for line in hunk.lines:
            if line.kind != "add":
                old_pos += 1
            if line.kind != "delete":
                rebuilt.append(line.text)
    rebuilt += old[old_pos:]
    assert rebuilt == new


@settings(max_examples=400, deadline=None)
@given(old=FILE, new=FILE, context=st.integers(0, 3))
def test_added_lines_match_difflib_opcodes(old: list[str], new: list[str], context: int) -> None:
    diff = parse_patch(make_patch(old, new, context, crlf=False))
    expected = {
        j + 1
        for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, old, new).get_opcodes()
        if tag in ("insert", "replace")
        for j in range(j1, j2)
    }
    assert diff.added == expected
    assert diff.changed <= diff.added <= diff.commentable <= set(range(1, len(new) + 1))
    assert diff.deleted <= set(range(1, len(old) + 1))
