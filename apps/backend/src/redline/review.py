"""From a pull request's files and the repository's settings to the findings to post."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from redline.analysis import Finding, Registry, SourceFile, changed_line_findings
from redline.analyzers.dockerfile import DockerfileAnalyzer
from redline.analyzers.python import PythonAnalyzer
from redline.analyzers.secrets import SecretsAnalyzer
from redline.analyzers.terraform import TerraformAnalyzer
from redline.analyzers.workflows import WorkflowAnalyzer
from redline.config import ActiveConfig
from redline.diff import DiffError, FileDiff, parse_patch
from redline.pr_files import ChangedFile

logger = logging.getLogger("redline.review")


@dataclass(frozen=True)
class ReviewResult:
    findings: list[Finding]
    skipped: list[tuple[str, str]]  # (path, reason) for changed files not analyzed
    config: ActiveConfig  # shown in the summary, with any problems (FR-18, FR-22)
    diffs: Mapping[str, FileDiff]  # parsed patches, to place findings as comments


def registry_for(config: ActiveConfig) -> Registry:
    registry = Registry()
    for analyzer in (
        SecretsAnalyzer(),
        WorkflowAnalyzer(),
        TerraformAnalyzer(config.config.required_tags),
        DockerfileAnalyzer(),
        PythonAnalyzer(),
    ):
        registry.register(analyzer)
    return registry


def analyze_pull_request(
    files: list[ChangedFile], contents: Mapping[str, str], config: ActiveConfig
) -> ReviewResult:
    registry, settings = registry_for(config), config.config.rule_settings()
    found: list[Finding] = []
    diffs: dict[str, FileDiff] = {}
    skipped: list[tuple[str, str]] = []
    for changed in files:
        path = changed.filename
        if changed.status == "removed":
            continue  # nothing added to comment on
        if config.config.is_ignored(path):
            skipped.append((path, "ignored by settings"))
            continue
        if changed.patch is None:
            skipped.append((path, "no diff from GitHub (binary, too large or only renamed)"))
            continue
        try:
            diffs[path] = parse_patch(changed.patch)
        except DiffError as exc:
            logger.warning("unreadable patch for %s: %s", path, exc)
            skipped.append((path, "diff could not be read"))
            continue
        found += registry.run(SourceFile(path, changed.patch, contents.get(path)), settings)
    return ReviewResult(changed_line_findings(found, diffs), skipped, config, diffs)
