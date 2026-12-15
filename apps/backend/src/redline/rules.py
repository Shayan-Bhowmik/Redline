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
    title: str  # short name for the dashboard; the full description is in ADR-003
    on_by_default: bool = True


RULES: dict[str, Rule] = {
    "SEC001": Rule(Severity.CRITICAL, "any", "AWS access key"),
    "SEC002": Rule(Severity.CRITICAL, "any", "Private key"),
    "SEC003": Rule(Severity.CRITICAL, "any", "GitHub token"),
    "SEC004": Rule(Severity.HIGH, "any", "Secret-like value with high entropy"),
    "GHA001": Rule(Severity.MEDIUM, "workflow", "Action not pinned to a commit SHA"),
    "GHA002": Rule(Severity.HIGH, "workflow", "Broad write permissions"),
    "GHA003": Rule(Severity.CRITICAL, "workflow", "pull_request_target checks out the PR head"),
    "GHA004": Rule(Severity.HIGH, "workflow", "Untrusted event data in a run script"),
    "GHA005": Rule(Severity.MEDIUM, "workflow", "Long-lived cloud keys instead of OIDC"),
    "GHA006": Rule(Severity.LOW, "workflow", "Job without a timeout"),
    "GHA007": Rule(Severity.LOW, "workflow", "No permissions block"),
    "TF001": Rule(
        Severity.CRITICAL, "terraform", "Remote access or database port open to the internet"
    ),
    "TF002": Rule(Severity.HIGH, "terraform", "IAM wildcard action or resource"),
    "TF003": Rule(Severity.HIGH, "terraform", "Public or unencrypted storage"),
    "TF004": Rule(Severity.HIGH, "terraform", "Literal secret in a sensitive argument"),
    "TF005": Rule(Severity.LOW, "terraform", "Provider or module without a version"),
    # Off unless the repo config lists required tags (ADR-003).
    "TF006": Rule(Severity.INFO, "terraform", "Missing required tags", on_by_default=False),
    "DKR001": Rule(Severity.MEDIUM, "dockerfile", "Container runs as root"),
    "DKR002": Rule(Severity.LOW, "dockerfile", "Base image without a pinned tag"),
    "DKR003": Rule(Severity.MEDIUM, "dockerfile", "Remote content run at build time"),
    "DKR004": Rule(Severity.HIGH, "dockerfile", "Secret in ENV or ARG"),
    "PY001": Rule(Severity.HIGH, "python", "eval or exec on non-constant input"),
    "PY002": Rule(Severity.HIGH, "python", "subprocess with shell=True"),
    "PY003": Rule(Severity.HIGH, "python", "Unsafe deserialization"),
    "PY004": Rule(Severity.MEDIUM, "python", "TLS verification turned off"),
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
