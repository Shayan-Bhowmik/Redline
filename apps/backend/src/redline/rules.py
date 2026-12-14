"""The version 1 rule catalog. Source of truth: docs/adr/ADR-003-rule-catalog.md."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

FileType = Literal["any", "workflow", "terraform", "dockerfile", "python"]


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        """Higher is more severe: critical 4 ... info 0."""
        return len(Severity) - 1 - list(Severity).index(self)


@dataclass(frozen=True)
class Rule:
    severity: Severity
    file_type: FileType
    on_by_default: bool = True


RULES: dict[str, Rule] = {
    "SEC001": Rule(Severity.CRITICAL, "any"),
    "SEC002": Rule(Severity.CRITICAL, "any"),
    "SEC003": Rule(Severity.CRITICAL, "any"),
    "SEC004": Rule(Severity.HIGH, "any"),
    "GHA001": Rule(Severity.MEDIUM, "workflow"),
    "GHA002": Rule(Severity.HIGH, "workflow"),
    "GHA003": Rule(Severity.CRITICAL, "workflow"),
    "GHA004": Rule(Severity.HIGH, "workflow"),
    "GHA005": Rule(Severity.MEDIUM, "workflow"),
    "GHA006": Rule(Severity.LOW, "workflow"),
    "GHA007": Rule(Severity.LOW, "workflow"),
    "TF001": Rule(Severity.CRITICAL, "terraform"),
    "TF002": Rule(Severity.HIGH, "terraform"),
    "TF003": Rule(Severity.HIGH, "terraform"),
    "TF004": Rule(Severity.HIGH, "terraform"),
    "TF005": Rule(Severity.LOW, "terraform"),
    # Off unless the repo config lists required tags (ADR-003).
    "TF006": Rule(Severity.INFO, "terraform", on_by_default=False),
    "DKR001": Rule(Severity.MEDIUM, "dockerfile"),
    "DKR002": Rule(Severity.LOW, "dockerfile"),
    "DKR003": Rule(Severity.MEDIUM, "dockerfile"),
    "DKR004": Rule(Severity.HIGH, "dockerfile"),
    "PY001": Rule(Severity.HIGH, "python"),
    "PY002": Rule(Severity.HIGH, "python"),
    "PY003": Rule(Severity.HIGH, "python"),
    "PY004": Rule(Severity.MEDIUM, "python"),
}


# Rules that all mean "a secret is on this line": on one line they are one issue (ADR-003).
SECRET_RULES = frozenset({"SEC001", "SEC002", "SEC003", "SEC004", "TF004", "DKR004"})


def file_type(path: str) -> FileType | None:
    """The ADR-003 file type of a repository path, or None if only `any` rules apply."""
    directory, _, name = path.rpartition("/")
    if directory == ".github/workflows" and name.endswith((".yml", ".yaml")):
        return "workflow"
    if name.endswith(".tf"):
        return "terraform"
    if name == "Dockerfile" or name.startswith("Dockerfile.") or name.endswith(".Dockerfile"):
        return "dockerfile"
    if name.endswith(".py"):
        return "python"
    return None
