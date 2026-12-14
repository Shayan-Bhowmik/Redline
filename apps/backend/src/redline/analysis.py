"""The analyzer plugin interface and registry. How to write an analyzer: docs/analyzers.md."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from redline.rules import RULES, FileType, Severity, file_type

logger = logging.getLogger("redline.analysis")


@dataclass(frozen=True)
class SourceFile:
    """One changed file as analyzers see it. Untrusted input: parse it, never execute it."""

    path: str
    patch: str | None  # unified diff from GitHub; None for binary or oversized files
    content: str | None = None  # the file after the change, when fetched; None otherwise


@dataclass(frozen=True)
class Finding:
    path: str
    line: int  # line number in the new version of the file
    rule_id: str
    severity: Severity
    message: str  # must never contain a full secret value
    suggestion: str | None = None

    @classmethod
    def of(
        cls, rule_id: str, path: str, line: int, message: str, suggestion: str | None = None
    ) -> "Finding":
        """A finding with the rule's catalog severity, so analyzers cannot drift from ADR-003."""
        return cls(path, line, rule_id, RULES[rule_id].severity, message, suggestion)


class Analyzer(Protocol):
    name: str
    rules: frozenset[str]  # every rule ID this analyzer may report

    def analyze(self, file: SourceFile) -> list[Finding]: ...


@dataclass(frozen=True)
class RuleSettings:
    """The part of a repository's settings the registry needs. P2-10 builds these from config."""

    overrides: Mapping[str, bool] = field(default_factory=dict)  # rule ID -> on or off
    min_severity: Severity = Severity.INFO

    def is_on(self, rule_id: str) -> bool:
        rule = RULES[rule_id]
        on = self.overrides.get(rule_id, rule.on_by_default)
        return on and rule.severity.rank >= self.min_severity.rank


class Registry:
    def __init__(self) -> None:
        self._analyzers: list[Analyzer] = []

    def register(self, analyzer: Analyzer) -> None:
        unknown = analyzer.rules - RULES.keys()
        if unknown:
            raise ValueError(f"{analyzer.name}: rules not in the catalog: {sorted(unknown)}")
        types = {RULES[r].file_type for r in analyzer.rules}
        if len(types) != 1:
            raise ValueError(f"{analyzer.name}: rules must share one file type, got {types}")
        for other in self._analyzers:
            if other.name == analyzer.name or other.rules & analyzer.rules:
                raise ValueError(f"{analyzer.name}: name or rules already registered")
        self._analyzers.append(analyzer)

    def select(self, path: str, settings: RuleSettings) -> list[Analyzer]:
        """Analyzers for this file's type that have at least one rule switched on."""
        wanted: set[FileType] = {"any"}
        kind = file_type(path)
        if kind:
            wanted.add(kind)
        return [
            a
            for a in self._analyzers
            if RULES[next(iter(a.rules))].file_type in wanted and any(map(settings.is_on, a.rules))
        ]

    def run(self, file: SourceFile, settings: RuleSettings) -> list[Finding]:
        """All enabled findings for one file. A failing analyzer is logged and skipped."""
        findings: list[Finding] = []
        for analyzer in self.select(file.path, settings):
            try:
                found = analyzer.analyze(file)
            except Exception as exc:
                # Type only: parser messages can quote file content, which may hold secrets.
                logger.error(
                    "analyzer %s failed on %s: %s", analyzer.name, file.path, type(exc).__name__
                )
                continue
            for finding in found:
                if finding.rule_id not in analyzer.rules:
                    logger.error(
                        "analyzer %s reported undeclared rule %s", analyzer.name, finding.rule_id
                    )
                elif settings.is_on(finding.rule_id):
                    findings.append(finding)
        return findings
