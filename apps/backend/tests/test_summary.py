"""The review summary: what it shows, and that it always fits GitHub's comment limit."""

from redline.analysis import Finding
from redline.config import load_config
from redline.summary import MAX_BYTES, _bounded, code, render

FINDINGS = [
    Finding.of("TF001", "infra/main.tf", 8, "Ingress from the whole internet on SSH (port 22)."),
    Finding.of("PY001", "app/tools.py", 8, "`eval` runs code built at run time."),
    Finding.of("PY001", "app/admin.py", 3, "`eval` runs code built at run time."),
    Finding.of("GHA001", ".github/workflows/ci.yml", 26, "`x/y@v2` is not pinned to a SHA."),
]
SKIPPED = [
    ("docs/logo.png", "no diff from GitHub (binary, too large or only renamed)"),
    ("vendor/x.tf", "ignored by settings"),
]
SETTINGS = "preset: strict\nrules: {GHA006: false}\nignore: ['vendor/**']\nrequired_tags: [Owner]\n"

EXPECTED = """\
## Redline review

**4 issue(s)** on the changed lines: 3 as inline comments, 1 listed below.

| Severity | Issues |
|---|---:|
| Critical | 1 |
| High | 2 |
| Medium | 1 |

**Rules triggered:** `TF001` × 1, `PY001` × 2, `GHA001` × 1

### Not shown inline

- **PY001** (high) `app/admin.py:3`: `eval` runs code built at run time.

<details><summary>Skipped files (2)</summary>

- `docs/logo.png`: no diff from GitHub (binary, too large or only renamed)
- `vendor/x.tf`: ignored by settings

</details>

<details><summary>Settings used</summary>

- Source: `.redline.yml` on the base branch
- Preset: `strict`, showing info severity and above
- Rules changed: `GHA006` off
- Ignored paths: `vendor/**`
- Required tags: `Owner`

</details>"""


def test_full_summary() -> None:
    assert render(FINDINGS, 3, [FINDINGS[2]], SKIPPED, load_config(SETTINGS)) == EXPECTED


def test_no_findings_and_defaults() -> None:
    body = render([], 0, [], [], load_config(None))
    assert "No issues found on the changed lines." in body
    assert "| Severity |" not in body and "Skipped files" not in body
    assert "- Source: built-in defaults\n- Preset: `balanced`, showing low severity" in body


def test_invalid_settings_are_flagged() -> None:
    body = render([], 0, [], [], load_config("preset: paranoid\n"))
    assert body.startswith("## Redline review\n\n> [!WARNING]\n> `.redline.yml` is invalid")
    assert "> - `preset` must be one of" in body
    assert "- Source: built-in defaults (the file was invalid)" in body


def test_rejected_review_says_why_everything_is_listed() -> None:
    body = render(FINDINGS, 0, FINDINGS, [], load_config(None), rejected=True)
    assert "0 as inline comments, 4 listed below" in body
    assert "GitHub could not place the inline comments" in body


def test_values_cannot_break_the_markdown() -> None:
    assert code("a`b.tf") == "`` a`b.tf ``"
    assert code("two\nlines") == "`two lines`"
    assert len(code("x" * 5000)) < 310


def test_huge_review_stays_under_the_limit() -> None:
    path = "deep/" * 60 + "名前.tf"  # long, multi-byte: bytes, not characters, are counted
    many = [Finding.of("PY001", f"{path}{i}", i, "`eval` runs code. " * 20) for i in range(20_000)]
    skipped = [(f"{path}{i}", "ignored by settings") for i in range(20_000)]
    settings = load_config(
        "ignore: [" + ", ".join(f"'{'p' * 500}{i}/**'" for i in range(40)) + "]\n"
        "required_tags: [" + ", ".join(f"T{i}" for i in range(40)) + "]\n"
    )
    body = render(many, 0, many, skipped, settings)
    assert len(body.encode()) <= MAX_BYTES
    assert "**20000 issue(s)**" in body and "more finding(s)" in body and "more file(s)" in body
    assert "and 20 more" in body  # 40 tags and 40 patterns, 20 shown each
    assert body.count("`ppp") == 20 and body.count("`T") == 20
    assert body.endswith("</details>")  # cut by whole items, so the markdown stays closed
    broken = load_config("rules: {" + ", ".join(f"R{i}: true" for i in range(5_000)) + "}\n")
    assert len(render(many, 0, many, skipped, broken).encode()) <= MAX_BYTES


def test_lists_are_cut_at_the_budget() -> None:
    items = ["- aaa", "- bbb", "- ccc"]  # 6 bytes each with the line break
    assert _bounded(items, 12, "x") == ["- aaa", "- bbb", "- … and 1 more x"]
    assert _bounded(items, 18, "x") == items
