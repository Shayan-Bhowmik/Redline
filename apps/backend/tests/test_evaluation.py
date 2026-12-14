"""The precision harness: its counting, its manifest checks, and the real corpus."""

from pathlib import Path
from textwrap import dedent

import pytest

from redline.evaluation import evaluate, load_manifest, table, with_fakes
from redline.rules import RULES

CORPUS = Path(__file__).resolve().parents[1] / "eval" / "corpus"


def write(root: Path, files: dict[str, str], manifest: str) -> Path:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(dedent(text).lstrip("\n"), encoding="utf-8")
    (root / "labels.yml").write_text(dedent(manifest), encoding="utf-8")
    return root


SMALL = {
    # line 1: unpinned action (GHA001), no permissions (GHA007); the job has no timeout (GHA006)
    "wf.yml": """
        on: push
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - uses: someone/action@v1
    """,
    "clean.yml": """
        on: push
        permissions:
          contents: read
        jobs:
          build:
            runs-on: ubuntu-latest
            timeout-minutes: 5
            steps:
              - uses: someone/action@v1
    """,
    "settings.py": 'API_TOKEN = "{{fake:github_token}}"\n',
}
MANIFEST = """
    settings: {preset: strict}
    sources: {}
    files:
      - path: wf.yml
        as: .github/workflows/wf.yml
        expect: [GHA001@6, GHA006@3, GHA005@2]
      - path: clean.yml
        as: .github/workflows/clean.yml
        expect: []
      - path: settings.py
        expect: [SEC004@1]
"""


def test_counts_tp_fp_fn_and_fp_rate(tmp_path: Path) -> None:
    result = evaluate(write(tmp_path, SMALL, MANIFEST))
    s = result.scores
    assert (s["GHA001"].tp, s["GHA001"].fp, s["GHA001"].fn) == (1, 1, 0)  # clean.yml line 9
    assert s["GHA001"].precision == 0.5 and s["GHA001"].recall == 1.0
    assert (s["GHA001"].negative_files, s["GHA001"].negative_files_hit) == (1, 1)
    assert s["GHA001"].fp_rate == 1.0
    assert (s["GHA005"].tp, s["GHA005"].fn) == (0, 1)  # labeled, not found
    assert s["GHA007"].fp == 1  # found on wf.yml, not labeled
    assert (s["GHA006"].tp, s["GHA006"].fp) == (1, 0)
    assert s["PY001"].precision is None  # nothing found, nothing labeled
    assert "FP GHA001 clean.yml:9" in result.misses
    assert "FN GHA005 wf.yml:2" in result.misses


def test_secret_rules_on_one_line_are_one_issue(tmp_path: Path) -> None:
    """The token is SEC003, labeled SEC004: one secret issue, counted under the label."""
    result = evaluate(write(tmp_path, SMALL, MANIFEST))
    assert (result.scores["SEC004"].tp, result.scores["SEC004"].fn) == (1, 0)
    assert result.scores["SEC003"].fp == 0


def test_fakes_replace_markers_the_same_way_every_run() -> None:
    text = "a={{fake:aws_key_id}} b={{fake:github_token}}\n{{fake:private_key}}"
    out = with_fakes(text)
    assert "{{" not in out and out == with_fakes(text)
    assert out.split()[0].startswith("a=AKIA") and len(out.split()[0]) == 22
    assert "-----BEGIN RSA " in out and " PRIVATE KEY-----" in out


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("GHA001@6", "GHA001@six"), "bad label"),
        (("GHA001@6", "GHA999@6"), "bad label"),
        (("path: clean.yml", "path: missing.yml"), "file missing"),
        (("expect: []", "source: nowhere\n        expect: []"), "unknown source"),
        (("preset: strict", "preset: paranoid"), "settings invalid"),
    ],
)
def test_manifest_mistakes_are_rejected(
    tmp_path: Path, change: tuple[str, str], message: str
) -> None:
    write(tmp_path, SMALL, MANIFEST.replace(*change))
    with pytest.raises(ValueError, match=message):
        load_manifest(tmp_path)


def test_table_has_every_rule_and_the_totals(tmp_path: Path) -> None:
    text = table(evaluate(write(tmp_path, SMALL, MANIFEST)))
    for rule in RULES:
        assert f"| {rule} |" in text
    assert "| **All rules** |" in text and "| **Own files** |" in text


def test_real_corpus_loads_and_runs() -> None:
    config, files, sources = load_manifest(CORPUS)
    assert config.config.preset == "strict"
    assert len(files) >= 50
    assert {f.source for f in files} - {"own"} == set(sources)
    for name in sources:  # each public source ships its license
        folder = name.replace("/", "_")
        assert (CORPUS / "public" / folder / "LICENSE").is_file()
    labeled = {rule for f in files for rule, _ in f.expected}
    assert labeled == set(RULES)  # every rule has at least one labeled example
    result = evaluate(CORPUS)
    assert result.files == len(files)


def test_own_files_commit_no_key_shaped_values() -> None:
    for path in (CORPUS / "own").rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert "AKIA" not in text.replace("AKIAIOSFODNN7EXAMPLE", ""), path
            assert "ghp_" not in text and "BEGIN RSA PRIVATE" not in text, path
