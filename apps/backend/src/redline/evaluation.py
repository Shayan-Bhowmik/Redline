"""Rule precision on a labeled corpus (P2-11).

Each corpus file is reviewed as a newly added file through the real pipeline (analyzers,
settings, changed-line filter, deduplication), and the findings are compared with the
hand-written labels in the manifest. Definitions, per rule:

- TP: a finding whose (line, rule) is labeled; FP: a finding that is not; FN: a label that
  was not found.
- precision = TP / (TP + FP); recall = TP / (TP + FN).
- false-positive rate = negative files with at least one finding of the rule / negative files,
  where a negative file is one the rule applies to (its file type) with no label for the rule.
"""

import random
import re
import string
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from redline.config import ActiveConfig, validate
from redline.pr_files import ChangedFile
from redline.review import analyze_pull_request
from redline.rules import RULES, SECRET_RULES, file_type

FAKE = re.compile(r"\{\{fake:(aws_key_id|github_token|private_key)\}\}")


@dataclass(frozen=True)
class CorpusFile:
    path: str  # relative to the corpus folder
    analyzed_as: str  # the repository path the pipeline sees (decides the file type)
    source: str  # "own" or a key of the manifest's sources
    expected: frozenset[tuple[str, int]]  # (rule ID, line)


@dataclass
class RuleScore:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    negative_files: int = 0
    negative_files_hit: int = 0

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None

    @property
    def fp_rate(self) -> float | None:
        return self.negative_files_hit / self.negative_files if self.negative_files else None


@dataclass
class Evaluation:
    files: int = 0
    scores: dict[str, RuleScore] = field(default_factory=lambda: {r: RuleScore() for r in RULES})
    by_group: dict[str, RuleScore] = field(default_factory=dict)  # "own", "public": totals
    misses: list[str] = field(default_factory=list)  # every FP and FN, for tuning


def with_fakes(text: str) -> str:
    """Own corpus files hold `{{fake:...}}` instead of key-shaped values, so nothing a secret
    scanner would block is committed; the values are made here, the same on every run."""
    rng = random.Random(20261214)  # noqa: S311 - fake test data, not a secret
    upper, alnum = string.ascii_uppercase + "234567", string.ascii_letters + string.digits
    make = {
        "aws_key_id": lambda: "AKIA" + "".join(rng.choices(upper, k=16)),
        "github_token": lambda: "ghp_" + "".join(rng.choices(alnum, k=36)),
        "private_key": lambda: "-----BEGIN RSA " + "PRIVATE KEY-----",
    }
    return FAKE.sub(lambda m: make[m[1]](), text)


def _label(text: str, where: str) -> tuple[str, int]:
    rule, _, line = text.partition("@")
    if rule not in RULES or not line.isdigit():
        raise ValueError(f"{where}: bad label {text!r} (want RULE@line)")
    return rule, int(line)


def load_manifest(corpus: Path) -> tuple[ActiveConfig, list[CorpusFile], dict[str, Any]]:
    data = yaml.safe_load((corpus / "labels.yml").read_text(encoding="utf-8"))
    config, problems = validate(data["settings"])
    if config is None:
        raise ValueError(f"corpus settings invalid: {problems}")
    sources: dict[str, Any] = data["sources"]
    files = []
    for entry in data["files"]:
        path = entry["path"]
        if not (corpus / path).is_file():
            raise ValueError(f"{path}: file missing")
        source = entry.get("source", "own")
        if source != "own" and source not in sources:
            raise ValueError(f"{path}: unknown source {source!r}")
        analyzed_as = entry.get("as", path)
        expected = frozenset(_label(e, path) for e in entry.get("expect") or [])
        files.append(CorpusFile(path, analyzed_as, source, expected))
    return ActiveConfig(config, "corpus"), files, sources


def _applies(rule: str, path: str) -> bool:
    kind = RULES[rule].file_type
    return kind == "any" or kind == file_type(path)


def _as_labeled(rule: str, line: int, expected: frozenset[tuple[str, int]]) -> tuple[str, int]:
    """Secret rules on one line are one issue (ADR-003): a secret finding meets a secret label
    of another secret rule on the same line, and is counted under the labeled rule."""
    if rule in SECRET_RULES and (rule, line) not in expected:
        for labeled, labeled_line in expected:
            if labeled_line == line and labeled in SECRET_RULES:
                return labeled, line
    return rule, line


def evaluate(corpus: Path) -> Evaluation:
    config, files, _ = load_manifest(corpus)
    result = Evaluation(files=len(files))
    for item in files:
        text = with_fakes((corpus / item.path).read_text(encoding="utf-8"))
        lines = text.splitlines()
        patch = f"@@ -0,0 +1,{len(lines)} @@\n" + "\n".join("+" + line for line in lines)
        changed = ChangedFile(item.analyzed_as, "added", len(lines), 0, patch)
        found = {
            _as_labeled(f.rule_id, f.line, item.expected)
            for f in analyze_pull_request([changed], {item.analyzed_as: text}, config).findings
        }
        group = result.by_group.setdefault("own" if item.source == "own" else "public", RuleScore())
        hits = Counter(rule for rule, _ in found)
        for rule, score in result.scores.items():
            if not _applies(rule, item.analyzed_as):
                continue
            labeled = {pair for pair in item.expected if pair[0] == rule}
            reported = {pair for pair in found if pair[0] == rule}
            tp, fp, fn = len(labeled & reported), len(reported - labeled), len(labeled - reported)
            for target in (score, group):
                target.tp, target.fp, target.fn = target.tp + tp, target.fp + fp, target.fn + fn
            if not labeled:
                score.negative_files += 1
                score.negative_files_hit += hits[rule] > 0
            result.misses += [f"FP {rule} {item.path}:{line}" for _, line in reported - labeled]
            result.misses += [f"FN {rule} {item.path}:{line}" for _, line in labeled - reported]
    result.misses.sort(key=lambda m: (m.split()[2], m))
    return result


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def table(result: Evaluation) -> str:
    rows = [
        "| Rule | Severity | Labeled | TP | FP | FN | Precision | Recall | FP rate (files) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    total = RuleScore()
    for rule, s in result.scores.items():
        rows.append(
            f"| {rule} | {RULES[rule].severity} | {s.tp + s.fn} | {s.tp} | {s.fp} | {s.fn} | "
            f"{_pct(s.precision)} | {_pct(s.recall)} | "
            f"{_pct(s.fp_rate)} ({s.negative_files_hit}/{s.negative_files}) |"
        )
        total.tp, total.fp, total.fn = total.tp + s.tp, total.fp + s.fp, total.fn + s.fn
    for name, s in [("All rules", total), *sorted(result.by_group.items())]:
        label = name if name == "All rules" else f"{name.capitalize()} files"
        rows.append(
            f"| **{label}** | | {s.tp + s.fn} | {s.tp} | {s.fp} | {s.fn} | "
            f"**{_pct(s.precision)}** | **{_pct(s.recall)}** | |"
        )
    return "\n".join(rows)
