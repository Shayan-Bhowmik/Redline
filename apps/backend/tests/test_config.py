"""Per-repo settings: changing a setting changes the findings; invalid settings fall back to
the defaults and the review result says why (the summary shows it, P3-03)."""

import base64
from textwrap import dedent
from typing import Any, cast

import httpx
import pytest

from redline.config import ActiveConfig, RepoConfig, fetch_config, load_config
from redline.github_app import GitHubApp
from redline.pr_files import ChangedFile
from redline.review import ReviewResult, analyze_pull_request
from redline.rules import Severity

WORKFLOW = dedent("""\
    on: push
    permissions: write-all
    jobs:
      build:
        runs-on: ubuntu-latest
        steps:
          - uses: someone/action@v1
""")
TERRAFORM = dedent("""\
    resource "aws_s3_bucket" "logs" {
      bucket = "logs"
    }
""")
FILES = {".github/workflows/ci.yml": WORKFLOW, "infra/generated/main.tf": TERRAFORM}


def added(text: str) -> str:
    lines = text.splitlines()
    return f"@@ -0,0 +1,{len(lines)} @@\n" + "\n".join("+" + line for line in lines)


def review(config_text: str | None) -> ReviewResult:
    files = [ChangedFile(p, "added", 1, 0, added(t)) for p, t in FILES.items()]
    return analyze_pull_request(files, FILES, load_config(config_text))


def rules(result: ReviewResult) -> set[str]:
    return {f.rule_id for f in result.findings}


# What the files hold: GHA002 high, GHA001 medium, GHA006 low, TF006 info (needs tags).
DEFAULT_RULES = {"GHA002", "GHA001", "GHA006"}


def test_no_file_uses_balanced_defaults() -> None:
    result = review(None)
    assert result.config == ActiveConfig(RepoConfig(), "defaults")
    assert result.config.config.severity == Severity.LOW
    assert rules(result) == DEFAULT_RULES


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ("preset: relaxed", {"GHA002", "GHA001"}),
        ("preset: balanced", DEFAULT_RULES),
        ("preset: strict", DEFAULT_RULES),
        ("preset: strict\nrequired_tags: [Owner]", DEFAULT_RULES | {"TF006"}),
        ("required_tags: [Owner]", DEFAULT_RULES),  # TF006 is info: hidden below strict
        ("required_tags: [Owner]\nmin_severity: info", DEFAULT_RULES | {"TF006"}),
        ("preset: relaxed\nmin_severity: high", {"GHA002"}),  # min_severity beats the preset
        ("preset: strict\nmin_severity: critical", set()),
        ("rules:\n  GHA001: false", {"GHA002", "GHA006"}),
        ("rules:\n  GHA006: off", {"GHA002", "GHA001"}),  # YAML off is false
        ("rules:\n  TF006: true\npreset: strict", DEFAULT_RULES),  # still needs tags
        ("required_tags: [Owner]\npreset: strict\nrules: {TF006: false}", DEFAULT_RULES),
        ("ignore: ['.github/']", set()),
    ],
)
def test_each_setting_changes_the_findings(config: str, expected: set[str]) -> None:
    result = review(config)
    assert result.config.problems == ()
    assert result.config.source == ".redline.yml"
    assert rules(result) == expected


def test_ignored_paths_are_skipped_and_listed() -> None:
    result = review("preset: strict\nrequired_tags: [Owner]\nignore: ['**/generated/**']")
    assert result.skipped == [("infra/generated/main.tf", "ignored by settings")]
    assert rules(result) == DEFAULT_RULES


@pytest.mark.parametrize(
    ("pattern", "path", "ignored"),
    [
        ("generated/", "generated/a.tf", True),
        ("generated/", "infra/generated/a.tf", True),  # no slash before: any depth
        ("/generated/", "infra/generated/a.tf", False),  # a leading slash anchors it
        ("*.lock", "deep/dir/poetry.lock", True),
        ("docs/*.md", "docs/a.md", True),
        ("docs/*.md", "docs/sub/a.md", False),  # * stays in one folder
        ("docs/**/*.md", "docs/sub/a.md", True),
        ("docs/**/*.md", "docs/a.md", True),
        ("infra/legacy/**", "infra/legacy/x/y.tf", True),
        ("infra/legacy/**", "infra/legacy2/y.tf", False),
        ("Dockerfile.?", "Dockerfile.a", True),
        ("Dockerfile.?", "Dockerfile.ab", False),
        ("a+b(c).tf", "a+b(c).tf", True),  # regex characters are literal
    ],
)
def test_ignore_patterns(pattern: str, path: str, ignored: bool) -> None:
    assert RepoConfig(ignore=(pattern,)).is_ignored(path) is ignored


INVALID = {
    "not YAML": "preset: [balanced",
    "a list": "- preset: strict",
    "a string": "strict",
    "unknown setting": "presets: strict",
    "unknown preset": "preset: paranoid",
    "unhashable preset": "preset: [strict]",
    "bad min_severity": "min_severity: severe",
    "list min_severity": "min_severity: [high]",
    "rules not a mapping": "rules: [GHA001]",
    "rule value not bool": "rules:\n  GHA001: disabled",
    "unknown rule": "rules:\n  GHA999: false",
    "ignore not a list": "ignore: generated/",
    "empty ignore entry": "ignore: ['']",
    "required_tags numbers": "required_tags: [1, 2]",
    "deep nesting": "a: " + "[" * 5000 + "]" * 5000,
}


@pytest.mark.parametrize("text", INVALID.values(), ids=INVALID.keys())
def test_invalid_config_falls_back_to_defaults_and_says_so(text: str) -> None:
    result = review(text)
    assert result.config.config == RepoConfig()
    assert result.config.source == ".redline.yml"
    assert result.config.problems  # what the summary will report
    assert rules(result) == DEFAULT_RULES


def test_one_bad_key_rejects_the_whole_file() -> None:
    """A half-applied file would be surprising; defaults are the safe choice (FR-22)."""
    result = review("preset: relaxed\nrules:\n  GHA999: false")
    assert result.config.problems == ("unknown rule `GHA999`",)
    assert rules(result) == DEFAULT_RULES


def test_problems_never_quote_the_file() -> None:
    secret = "hunter2-not-a-real-password"
    config = load_config(f'preset: "{secret}\nrules: [')
    assert config.problems == ("the file is not valid YAML (line 2)",)
    long_key = "x" * 500
    (problem,) = load_config(f"{long_key}: 1").problems
    assert len(problem) < 80


def test_empty_file_is_valid() -> None:
    assert load_config("") == ActiveConfig(RepoConfig(), ".redline.yml")
    assert load_config("# only a comment\n") == ActiveConfig(RepoConfig(), ".redline.yml")


class FakeApp:
    """Stands in for GitHubApp; the HTTP path itself is covered in test_pr_files."""

    def __init__(self, response: Any = None, status: int = 200) -> None:
        self.response, self.status = response, status
        self.calls: list[tuple[str, dict[str, str] | None]] = []

    def installation_token(self, installation_id: int) -> str:
        return "ghs_test"

    def get(self, path: str, bearer: str, params: dict[str, str] | None = None) -> Any:
        self.calls.append((path, params))
        if self.status != 200:
            request = httpx.Request("GET", path)
            raise httpx.HTTPStatusError(
                "error", request=request, response=httpx.Response(self.status, request=request)
            )
        return self.response


def fetch(app: FakeApp, ref: str | None = "base123") -> ActiveConfig:
    return fetch_config(cast(GitHubApp, app), 42, "o/r", ref)


def file(text: str, **extra: Any) -> dict[str, Any]:
    raw = text.encode()
    body = {"type": "file", "encoding": "base64", "size": len(raw)}
    return body | {"content": base64.b64encode(raw).decode()} | extra


def test_fetch_reads_the_file_at_the_base_commit() -> None:
    app = FakeApp(file("preset: strict\n"))
    assert fetch(app).config.preset == "strict"
    assert app.calls == [("/repos/o/r/contents/.redline.yml", {"ref": "base123"})]


def test_fetch_without_ref_reads_the_default_branch() -> None:
    app = FakeApp(file("preset: relaxed\n"))
    assert fetch(app, None).config.preset == "relaxed"
    assert app.calls == [("/repos/o/r/contents/.redline.yml", None)]


def test_missing_file_means_defaults_without_problems() -> None:
    assert fetch(FakeApp(status=404)) == ActiveConfig(RepoConfig(), "defaults")


def test_other_errors_raise_so_the_job_is_retried() -> None:
    with pytest.raises(httpx.HTTPStatusError):
        fetch(FakeApp(status=502))


@pytest.mark.parametrize(
    "response",
    [
        file("preset: strict\n", size=70_000),
        {"type": "dir"},
        file("x", encoding="none"),
        {
            "type": "file",
            "encoding": "base64",
            "size": 3,
            "content": base64.b64encode(b"\xff\xfe").decode(),
        },
    ],
)
def test_unreadable_file_falls_back_and_says_so(response: Any) -> None:
    config = fetch(FakeApp(response))
    assert config.config == RepoConfig()
    assert config.problems


def test_dashboard_settings_used_when_there_is_no_file() -> None:
    active = load_config(None, {"preset": "strict", "ignore": ["docs/"]})
    assert (active.source, active.config.preset, active.config.ignore) == (
        "dashboard",
        "strict",
        ("docs/",),
    )


@pytest.mark.parametrize(
    ("text", "preset", "ignore"),
    [
        ("preset: relaxed\n", "relaxed", ("docs/",)),  # the file's key wins, others stay
        ("ignore: []\n", "strict", ()),  # even an empty list in the file wins
        ("", "strict", ("docs/",)),  # an empty file changes nothing
    ],
)
def test_file_keys_win_over_the_dashboard(text: str, preset: str, ignore: tuple[str, ...]) -> None:
    active = load_config(text, {"preset": "strict", "ignore": ["docs/"]})
    assert (active.source, active.config.preset, active.config.ignore) == (
        ".redline.yml and dashboard",
        preset,
        ignore,
    )


def test_invalid_dashboard_settings_fall_back_to_defaults() -> None:
    active = load_config(None, {"preset": "paranoid"})
    assert active.config == RepoConfig()
    assert active.problems and active.source == "dashboard"
