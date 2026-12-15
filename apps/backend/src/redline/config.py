"""Per-repository settings (FR-20 to FR-23).

The settings come from `.redline.yml` in the repository root, read at the pull request's base
commit, so a pull request cannot switch off the rules that would flag it. Settings saved in the
dashboard (P4-04) go through the same `validate`, and a key set in the file wins over the
dashboard (owner decision 2026-12-14). Invalid settings fall back to the defaults as a whole,
and the problems are kept for the review summary.
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx
import yaml

from redline.analysis import RuleSettings
from redline.github_app import GitHubApp
from redline.pr_files import decode_file
from redline.rules import RULES, Severity

logger = logging.getLogger("redline.config")

CONFIG_PATH = ".redline.yml"
DASHBOARD = "dashboard"
BOTH = f"{CONFIG_PATH} and {DASHBOARD}"
MAX_CONFIG_BYTES = 64_000
PRESETS = {"relaxed": Severity.MEDIUM, "balanced": Severity.LOW, "strict": Severity.INFO}
DEFAULT_PRESET = "balanced"
KEYS = ("preset", "min_severity", "rules", "ignore", "required_tags")


@dataclass(frozen=True)
class RepoConfig:
    preset: str = DEFAULT_PRESET
    min_severity: Severity | None = None  # None: the preset's
    rules: Mapping[str, bool] = field(default_factory=dict)  # rule ID -> on or off
    ignore: tuple[str, ...] = ()  # path patterns, gitignore-like
    required_tags: frozenset[str] = frozenset()  # TF006

    @property
    def severity(self) -> Severity:
        return self.min_severity or PRESETS[self.preset]

    def rule_settings(self) -> RuleSettings:
        overrides = dict(self.rules)
        if self.required_tags:
            overrides.setdefault("TF006", True)  # ADR-003: TF006 runs once tags are listed
        return RuleSettings(overrides, self.severity)

    def is_ignored(self, path: str) -> bool:
        return any(_pattern(p).fullmatch(path) for p in self.ignore)


@dataclass(frozen=True)
class ActiveConfig:
    """The settings a review used, where they came from, and why a file was rejected."""

    config: RepoConfig
    source: str  # CONFIG_PATH, DASHBOARD, BOTH, or "defaults" when neither has settings
    problems: tuple[str, ...] = ()  # non-empty: the file was invalid and defaults were used


def _pattern(glob: str) -> re.Pattern[str]:
    """gitignore-like: `*` and `?` stay inside one folder, `**` crosses folders, a trailing
    slash means everything below, and a pattern is anchored to the root only when it has a
    slash at the start or in the middle (otherwise it matches at any depth)."""
    glob = glob.strip()
    anchored = "/" in glob.rstrip("/")
    glob = glob.lstrip("/")
    if glob.endswith("/"):
        glob += "**"
    if not anchored:
        glob = "**/" + glob
    out = ""
    for token in re.split(r"(\*\*/|\*\*|\*|\?)", glob):
        out += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(
            token, re.escape(token)
        )
    return re.compile(out)


def _name(value: object) -> str:
    """A short, printable form of a user's key for messages."""
    text = str(value)
    return text if len(text) <= 40 else text[:37] + "..."


def validate(data: object) -> tuple[RepoConfig | None, list[str]]:
    """A config from parsed settings, or None and every problem found."""
    if data is None:
        return RepoConfig(), []  # an empty file
    if not isinstance(data, dict):
        return None, ["the file must be a mapping of settings (key: value)"]
    problems = [f"unknown setting `{_name(k)}`" for k in data if k not in KEYS]

    preset = data.get("preset", DEFAULT_PRESET)
    if not isinstance(preset, str) or preset not in PRESETS:
        problems.append(f"`preset` must be one of {', '.join(PRESETS)}")
    min_severity = None
    if "min_severity" in data:
        try:
            min_severity = Severity(data["min_severity"])
        except ValueError:
            problems.append(f"`min_severity` must be one of {', '.join(s.value for s in Severity)}")

    rules = data.get("rules") or {}
    if not isinstance(rules, dict) or not all(isinstance(v, bool) for v in rules.values()):
        problems.append("`rules` must map rule IDs to true or false")
        rules = {}
    problems += [f"unknown rule `{_name(r)}`" for r in rules if r not in RULES]

    lists: dict[str, tuple[str, ...]] = {}
    for key in ("ignore", "required_tags"):
        value = data.get(key) or []
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            problems.append(f"`{key}` must be a list of non-empty strings")
            value = []
        lists[key] = tuple(value)

    if problems:
        return None, problems
    return RepoConfig(
        preset=preset,
        min_severity=min_severity,
        rules=rules,
        ignore=lists["ignore"],
        required_tags=frozenset(lists["required_tags"]),
    ), []


def load_config(text: str | None, dashboard: Mapping[str, object] | None = None) -> ActiveConfig:
    """The active settings for a repository file's text (None: no file) and the settings saved
    in the dashboard. A key set in the file wins over the dashboard's."""
    if text is None:
        if not dashboard:
            return ActiveConfig(RepoConfig(), "defaults")
        saved, problems = validate(dict(dashboard))  # checked on save; checked again here
        if saved is not None:
            return ActiveConfig(saved, DASHBOARD)
        return ActiveConfig(RepoConfig(), DASHBOARD, tuple(problems))
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        # Only the position: parser messages can quote the file.
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark is not None else ""
        problems = [f"the file is not valid YAML{where}"]
    except RecursionError:
        problems = ["the file is nested too deeply"]
    else:
        data = {} if data is None else data  # an empty file
        merged = {**dashboard, **data} if dashboard and isinstance(data, dict) else data
        config, problems = validate(merged)
        if config is not None:
            return ActiveConfig(config, BOTH if dashboard else CONFIG_PATH)
    return ActiveConfig(RepoConfig(), CONFIG_PATH, tuple(problems))


def fetch_config(
    app: GitHubApp,
    installation_id: int,
    repo_full_name: str,
    ref: str | None,
    dashboard: Mapping[str, object] | None = None,
) -> ActiveConfig:
    """The settings in the repository at `ref` (None: the default branch) over the dashboard's;
    defaults when neither has any."""
    token = app.installation_token(installation_id)
    params = {"ref": ref} if ref else None
    try:
        data = app.get(f"/repos/{repo_full_name}/contents/{quote(CONFIG_PATH)}", token, params)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return load_config(None, dashboard)
        raise  # anything else: the job is retried
    if isinstance(data, dict) and data.get("size", 0) > MAX_CONFIG_BYTES:
        return ActiveConfig(RepoConfig(), CONFIG_PATH, ("the file is larger than 64 KB",))
    text = decode_file(data)
    if text is None:
        return ActiveConfig(RepoConfig(), CONFIG_PATH, ("the file is not a readable text file",))
    return load_config(text, dashboard)
