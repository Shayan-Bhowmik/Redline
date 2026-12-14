from hypothesis import given, settings
from hypothesis import strategies as st

from redline.analysis import Finding, changed_line_findings
from redline.diff import FileDiff, parse_patch
from redline.rules import RULES, SECRET_RULES

# main.tf: line 1 context, 2 changed, 3 added, 4 context; old line 2 deleted.
TF = parse_patch('@@ -1,3 +1,4 @@\n a\n-b\n+B\n+key = "AKIA..."\n c')
PY = parse_patch("@@ -0,0 +1,2 @@\n+import subprocess\n+subprocess.run(eval(x), shell=True)")
DIFFS = {"main.tf": TF, "app.py": PY}


def f(rule: str, path: str = "main.tf", line: int = 3) -> Finding:
    return Finding.of(rule, path, line, f"{rule} message")


def keys(findings: list[Finding]) -> list[tuple[str, str, int]]:
    return [(x.rule_id, x.path, x.line) for x in findings]


def test_untouched_lines_never_appear() -> None:
    found = [
        f("TF002", line=1),  # context line
        f("TF002", line=4),  # context line
        f("TF002", line=9),  # outside every hunk
        f("TF002", line=2),  # changed line: kept
        f("TF005", path="other.tf", line=1),  # file not in this pull request's diffs
    ]
    assert keys(changed_line_findings(found, DIFFS)) == [("TF002", "main.tf", 2)]


def test_file_without_patch_reports_nothing() -> None:
    assert (
        changed_line_findings([f("SEC002", "logo.png", 1)], {"logo.png": parse_patch(None)}) == []
    )


def test_same_rule_twice_reported_once() -> None:
    assert len(changed_line_findings([f("TF002"), f("TF002")], DIFFS)) == 1


def test_secret_rules_on_one_line_collapse_to_most_severe() -> None:
    # A hardcoded AWS key in Terraform: SEC001 (critical) and TF004 (high) are one issue.
    assert keys(changed_line_findings([f("TF004"), f("SEC001"), f("SEC004")], DIFFS)) == [
        ("SEC001", "main.tf", 3)
    ]


def test_secret_tie_keeps_catalog_order_whatever_the_input_order() -> None:
    for found in ([f("TF004"), f("SEC004")], [f("SEC004"), f("TF004")]):
        assert keys(changed_line_findings(found, DIFFS)) == [("SEC004", "main.tf", 3)]


def test_different_issues_on_one_line_all_kept() -> None:
    found = [f("PY002", "app.py", 2), f("PY001", "app.py", 2), f("SEC004", "app.py", 2)]
    assert sorted(keys(changed_line_findings(found, DIFFS))) == [
        ("PY001", "app.py", 2),
        ("PY002", "app.py", 2),
        ("SEC004", "app.py", 2),
    ]


def test_secret_on_another_line_is_another_issue() -> None:
    assert len(changed_line_findings([f("SEC001", line=2), f("SEC001", line=3)], DIFFS)) == 2


def test_sorted_by_severity_then_location() -> None:
    found = [
        f("TF005", line=2),  # low
        f("PY004", "app.py", 2),  # medium
        f("TF001", line=3),  # critical
        f("TF002", line=2),  # high
        f("PY001", "app.py", 2),  # high
    ]
    assert keys(changed_line_findings(found, DIFFS)) == [
        ("TF001", "main.tf", 3),
        ("PY001", "app.py", 2),
        ("TF002", "main.tf", 2),
        ("PY004", "app.py", 2),
        ("TF005", "main.tf", 2),
    ]


# --- property: any findings, any diff ---------------------------------------------------------

PATHS = ("a.tf", "b.py")
FINDINGS = st.lists(
    st.builds(
        Finding.of,
        rule_id=st.sampled_from(sorted(RULES)),
        path=st.sampled_from(PATHS),
        line=st.integers(1, 8),
        message=st.just("m"),
    ),
    max_size=30,
)
ADDED = st.frozensets(st.integers(1, 8))


@settings(max_examples=400, deadline=None)
@given(found=FINDINGS, added_a=ADDED, added_b=ADDED)
def test_properties(found: list[Finding], added_a: frozenset[int], added_b: frozenset[int]) -> None:
    empty: frozenset[int] = frozenset()
    diffs = {
        "a.tf": FileDiff((), added_a, empty, empty, added_a),
        "b.py": FileDiff((), added_b, empty, empty, added_b),
    }
    out = changed_line_findings(found, diffs)

    # 1. Only changed lines.
    assert all(x.line in diffs[x.path].added for x in out)
    # 2. Each issue once: no repeated rule on a line, at most one secret per line.
    assert len({(x.path, x.line, x.rule_id) for x in out}) == len(out)
    secrets = [(x.path, x.line) for x in out if x.rule_id in SECRET_RULES]
    assert len(set(secrets)) == len(secrets)
    # 3. Nothing on a changed line is lost: every input is covered by an output that is
    #    the same issue and at least as severe.
    for x in found:
        if x.line in diffs[x.path].added:
            assert any(
                y.path == x.path
                and y.line == x.line
                and (y.rule_id == x.rule_id or {x.rule_id, y.rule_id} <= SECRET_RULES)
                and y.severity.rank >= x.severity.rank
                for y in out
            )
    # 4. Most severe first.
    ranks = [x.severity.rank for x in out]
    assert ranks == sorted(ranks, reverse=True)
