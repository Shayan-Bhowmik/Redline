import re
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from redline.analysis import Analyzer, Finding, Registry, RuleSettings, SourceFile
from redline.rules import RULES, Severity, file_type

ADR = Path(__file__).resolve().parents[3] / "docs" / "adr" / "ADR-003-rule-catalog.md"
ADR_TYPES = {
    "any": "any",
    "workflow": "workflow",
    "Terraform": "terraform",
    "Dockerfile": "dockerfile",
    "Python": "python",
}


@dataclass
class Dummy:
    """A test analyzer: reports `report` for every file, or raises `error`."""

    name: str
    rules: frozenset[str]
    report: list[str] = field(default_factory=list)
    error: Exception | None = None

    def analyze(self, file: SourceFile) -> list[Finding]:
        if self.error:
            raise self.error
        return [Finding.of(rule, file.path, 1, f"{rule} found") for rule in self.report]


def dummy(name: str, *rules: str, report: tuple[str, ...] | None = None) -> Dummy:
    return Dummy(name, frozenset(rules), list(rules if report is None else report))


def registry(*analyzers: Analyzer) -> Registry:
    reg = Registry()
    for a in analyzers:
        reg.register(a)
    return reg


def ids(findings: list[Finding]) -> list[str]:
    return sorted(f.rule_id for f in findings)


def test_catalog_matches_adr_003() -> None:
    rows = re.findall(r"^\| ([A-Z]{2,3}\d{3}) \| (\w+) \| (\w+) \|", ADR.read_text("utf-8"), re.M)
    adr = {rule: (Severity(sev), ADR_TYPES[kind]) for rule, sev, kind in rows}
    assert len(adr) == 25
    assert {r: (v.severity, v.file_type) for r, v in RULES.items()} == adr
    assert [r for r, v in RULES.items() if not v.on_by_default] == ["TF006"]


def test_severity_rank_orders_critical_first() -> None:
    ranked = sorted(Severity, key=lambda s: s.rank, reverse=True)
    assert ranked == ["critical", "high", "medium", "low", "info"]


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        (".github/workflows/ci.yml", "workflow"),
        (".github/workflows/deploy.yaml", "workflow"),
        (".github/workflows/nested/ci.yml", None),  # GitHub only runs the top folder
        ("docs/.github/workflows/ci.yml", None),
        (".github/dependabot.yml", None),
        ("infra/main.tf", "terraform"),
        ("main.tf.json", None),
        ("Dockerfile", "dockerfile"),
        ("apps/backend/Dockerfile", "dockerfile"),
        ("Dockerfile.dev", "dockerfile"),
        ("api.Dockerfile", "dockerfile"),
        ("dockerfile", None),
        ("src/app.py", "python"),
        ("README.md", None),
    ],
)
def test_file_type(path: str, kind: str | None) -> None:
    assert file_type(path) == kind


def test_dummy_analyzer_registered_and_returns_finding() -> None:
    reg = registry(dummy("py", "PY002"))
    [finding] = reg.run(SourceFile("app.py", "@@ -0,0 +1 @@\n+x"), RuleSettings())
    assert finding == Finding(
        path="app.py", line=1, rule_id="PY002", severity=Severity.HIGH, message="PY002 found"
    )


def test_analyzers_selected_by_file_type() -> None:
    py, tf, secrets = dummy("py", "PY001"), dummy("tf", "TF001"), dummy("sec", "SEC001")
    reg = registry(py, tf, secrets)
    on = RuleSettings()
    assert reg.select("src/app.py", on) == [py, secrets]
    assert reg.select("infra/main.tf", on) == [tf, secrets]
    assert reg.select("README.md", on) == [secrets]  # "any" rules apply everywhere


def test_settings_switch_rules_and_analyzers() -> None:
    py = dummy("py", "PY001", "PY004")
    reg = registry(py)
    file = SourceFile("app.py", None)
    assert ids(reg.run(file, RuleSettings())) == ["PY001", "PY004"]
    assert ids(reg.run(file, RuleSettings(overrides={"PY004": False}))) == ["PY001"]
    assert ids(reg.run(file, RuleSettings(min_severity=Severity.HIGH))) == ["PY001"]
    all_off = RuleSettings(overrides={"PY001": False, "PY004": False})
    assert reg.select("app.py", all_off) == []  # nothing on: analyzer not even run


def test_off_by_default_rule_needs_override() -> None:
    tags = dummy("tags", "TF006")
    reg = registry(tags)
    file = SourceFile("main.tf", None)
    assert reg.run(file, RuleSettings()) == []
    assert ids(reg.run(file, RuleSettings(overrides={"TF006": True}))) == ["TF006"]
    strict_enough = RuleSettings(overrides={"TF006": True}, min_severity=Severity.LOW)
    assert reg.run(file, strict_enough) == []  # info is below the minimum


def test_failing_analyzer_skipped_without_leaking_its_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = Dummy("broken", frozenset({"SEC004"}), error=ValueError("password=hunter2-secret"))
    reg = registry(broken, dummy("py", "PY002"))
    assert ids(reg.run(SourceFile("app.py", None), RuleSettings())) == ["PY002"]
    assert "analyzer broken failed on app.py: ValueError" in caplog.text
    assert "hunter2" not in caplog.text


def test_undeclared_rule_finding_dropped(caplog: pytest.LogCaptureFixture) -> None:
    reg = registry(dummy("py", "PY001", report=("PY001", "PY002")))
    assert ids(reg.run(SourceFile("app.py", None), RuleSettings())) == ["PY001"]
    assert "reported undeclared rule PY002" in caplog.text


@pytest.mark.parametrize(
    ("analyzers", "error"),
    [
        ([dummy("x", "XX999")], "not in the catalog"),
        ([dummy("x", "PY001", "TF001")], "share one file type"),
        ([dummy("x", "PY001"), dummy("x", "PY002")], "already registered"),
        ([dummy("x", "PY001"), dummy("y", "PY001")], "already registered"),
    ],
)
def test_register_rejects_bad_analyzers(analyzers: list[Dummy], error: str) -> None:
    with pytest.raises(ValueError, match=error):
        registry(*analyzers)
