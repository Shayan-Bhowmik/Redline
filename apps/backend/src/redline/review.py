"""From a pull request's files and the repository's settings to the findings to post."""

import logging
import re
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

# Guardrails (FR-12, FR-17); the PRD sets no numbers, these are the owner-visible defaults.
MAX_FILE_CHANGES = 2_000  # changed lines in one file; more is skipped as too large
MAX_TOTAL_CHANGES = 10_000  # changed lines analyzed per review; later files are skipped
MAX_FINDINGS = 50  # shown per review, most severe first; the summary counts the rest

LOCKFILES = frozenset(
    {
        "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb",
        "poetry.lock", "Pipfile.lock", "uv.lock", "pdm.lock", "Cargo.lock", "Gemfile.lock",
        "composer.lock", "go.sum", "mix.lock", "Podfile.lock", "packages.lock.json",
        ".terraform.lock.hcl", "flake.lock",
    }
)  # fmt: skip
# Narrow on purpose: dist/ and build/ can hold real config, so they are still reviewed.
GENERATED = re.compile(
    r"(^|/)(node_modules|vendor|__generated__)/"
    r"|\.(min\.js|min\.css|map)$|_pb2(_grpc)?\.py$|\.pb\.go$|\.generated\.[^/]+$"
)
BINARY = frozenset(
    (
        "png jpg jpeg gif webp ico bmp tiff pdf zip gz tgz bz2 xz 7z rar jar war whl exe dll so "
        "dylib bin class pyc o a woff woff2 ttf otf eot mp3 mp4 mov avi wav ogg webm psd sqlite db"
    ).split()
)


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


def select_files(
    files: list[ChangedFile], config: ActiveConfig
) -> tuple[list[ChangedFile], list[tuple[str, str]]]:
    """(to analyze, skipped with a reason). Removed files are neither: nothing to review."""
    analyzed: list[ChangedFile] = []
    skipped: list[tuple[str, str]] = []
    total = 0
    for changed in files:
        if changed.status == "removed":
            continue
        reason = _skip_reason(changed, config)
        size = changed.additions + changed.deletions
        if not reason and total + size > MAX_TOTAL_CHANGES:
            reason = f"review size limit reached ({MAX_TOTAL_CHANGES:,} changed lines)"
        if reason:
            skipped.append((changed.filename, reason))
        else:
            analyzed.append(changed)
            total += size
    return analyzed, skipped


def _skip_reason(changed: ChangedFile, config: ActiveConfig) -> str | None:
    path = changed.filename
    name = path.rpartition("/")[2]
    if config.config.is_ignored(path):
        return "ignored by settings"
    if name in LOCKFILES:
        return "lockfile"
    if GENERATED.search(path):
        return "generated file"
    if name.rpartition(".")[2].lower() in BINARY and "." in name:
        return "binary file"
    if changed.patch is None:
        return "no diff from GitHub (binary, too large or only renamed)"
    size = changed.additions + changed.deletions
    if size > MAX_FILE_CHANGES:
        return f"too large to review ({size:,} changed lines, limit {MAX_FILE_CHANGES:,})"
    return None


def analyze_pull_request(
    files: list[ChangedFile], contents: Mapping[str, str], config: ActiveConfig
) -> ReviewResult:
    registry, settings = registry_for(config), config.config.rule_settings()
    found: list[Finding] = []
    diffs: dict[str, FileDiff] = {}
    analyzed, skipped = select_files(files, config)
    for changed in analyzed:
        path = changed.filename
        if changed.patch is None:  # select_files skips these; this narrows the type
            continue
        try:
            diffs[path] = parse_patch(changed.patch)
        except DiffError as exc:
            logger.warning("unreadable patch for %s: %s", path, exc)
            skipped.append((path, "diff could not be read"))
            continue
        found += registry.run(SourceFile(path, changed.patch, contents.get(path)), settings)
    return ReviewResult(changed_line_findings(found, diffs), skipped, config, diffs)
