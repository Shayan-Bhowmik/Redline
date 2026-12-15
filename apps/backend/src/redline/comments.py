"""Place findings on the pull request diff as review comments (path, line, side).

GitHub anchors a comment by `line` and `side` (the older `position` field is closing down).
Findings are on new-file lines, so the side is always RIGHT and `line` is the new-file line
number; GitHub only accepts lines the diff shows.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from redline.analysis import Finding
from redline.diff import FileDiff


@dataclass(frozen=True)
class ReviewComment:
    path: str
    line: int  # new-file line number, shown in the diff
    body: str

    def payload(self) -> dict[str, str | int]:
        """One entry of the `comments` array of POST /repos/{o}/{r}/pulls/{n}/reviews."""
        return {"path": self.path, "line": self.line, "side": "RIGHT", "body": self.body}


def place_comments(
    findings: Iterable[Finding], diffs: Mapping[str, FileDiff]
) -> tuple[list[ReviewComment], list[Finding]]:
    """Inline comments for findings the diff can anchor; the rest belong in the summary (FR-15)."""
    comments: list[ReviewComment] = []
    unplaced: list[Finding] = []
    for finding in findings:
        diff = diffs.get(finding.path)
        if diff is None or finding.line not in diff.commentable:
            unplaced.append(finding)
        else:
            comments.append(ReviewComment(finding.path, finding.line, body(finding)))
    return comments, unplaced


def body(finding: Finding) -> str:
    text = f"**{finding.rule_id}** ({finding.severity}): {finding.message}"
    return f"{text}\n\n{finding.suggestion}" if finding.suggestion else text
