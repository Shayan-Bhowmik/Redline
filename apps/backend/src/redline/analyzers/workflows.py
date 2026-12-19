"""GHA001-GHA007: GitHub Actions workflow files (ADR-003).

Parses with yaml.compose: a node tree with line numbers, no Python objects built from the file.
"""

import re
from collections.abc import Iterator

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from redline.analysis import Finding, SourceFile

FULL_SHA = re.compile(r"[0-9a-fA-F]{40}")
FIRST_PARTY_OWNERS = {"actions", "github"}  # exempt from GHA001 (ADR-003)
# SLSA's builders must be called by release tag (@vX.Y.Z): they verify their own ref and a SHA
# breaks provenance generation (slsa-github-generator README, read 2026-12-14; P8-01).
SLSA_BUILDERS = "slsa-framework/slsa-github-generator/.github/workflows/"
RELEASE_TAG = re.compile(r"v\d+\.\d+\.\d+")
BROAD_WRITE_SCOPES = {"contents", "actions", "packages", "id-token"}
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}")
# Attacker-controlled context: GitHub Security Lab's list, plus review comments, discussions
# and workflow_run branch names, which outsiders control the same way.
UNTRUSTED = re.compile(
    r"github\.(?:head_ref|event\.(?:"
    r"(?:issue|pull_request|discussion)\.(?:title|body)"
    r"|(?:comment|review|review_comment)\.body"
    r"|pages\b[^}]*?\.page_name"
    r"|(?:commits\b[^}]*?|head_commit)\.(?:message|author\.(?:email|name))"
    r"|pull_request\.head\.(?:ref|label|repo\.default_branch)"
    r"|workflow_run\.head_branch))"
)
PR_HEAD = re.compile(
    r"github\.event\.pull_request\.head\.(?:sha|ref)|github\.head_ref|refs/pull/|gh pr checkout"
)
CLOUD_KEY_INPUTS = {"aws-access-key-id", "aws-secret-access-key", "credentials_json", "creds"}
CLOUD_KEY_ENV = {
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AZURE_CREDENTIALS",
    "ARM_CLIENT_SECRET",
    "GOOGLE_CREDENTIALS",
}

Pair = tuple[ScalarNode, Node]


def entries(node: Node | None) -> dict[str, Pair]:
    """A YAML mapping's entries by key text; empty for anything else."""
    if not isinstance(node, MappingNode):
        return {}
    return {k.value: (k, v) for k, v in node.value if isinstance(k, ScalarNode)}


def value(node: Node | None, key: str) -> Node | None:
    pair = entries(node).get(key)
    return pair[1] if pair else None


def text(node: Node | None) -> str:
    return node.value if isinstance(node, ScalarNode) else ""


def line_of(node: Node) -> int:
    return node.start_mark.line + 1


class WorkflowAnalyzer:
    name = "workflows"
    rules = frozenset({f"GHA00{n}" for n in range(1, 8)})

    def analyze(self, file: SourceFile) -> list[Finding]:
        if file.content is None:
            return []  # rules need the whole file
        try:
            root = yaml.compose(file.content, Loader=yaml.SafeLoader)
        except (yaml.YAMLError, RecursionError):
            return []  # not valid YAML: GitHub rejects it too, nothing to review
        if not isinstance(root, MappingNode):
            return []
        return list(_Review(file.path, file.content.split("\n"), root).findings())


class _Review:
    def __init__(self, path: str, lines: list[str], root: MappingNode) -> None:
        self.path, self.lines, self.root = path, lines, root
        self.jobs = [(k, v) for k, v in entries(value(root, "jobs")).values()]

    def finding(self, rule: str, line: int, message: str, suggestion: str) -> Finding:
        return Finding.of(rule, self.path, line, message, suggestion)

    def steps(self, job: Node) -> Iterator[Node]:
        node = value(job, "steps")
        if isinstance(node, SequenceNode):
            yield from (s for s in node.value if isinstance(s, MappingNode))

    def findings(self) -> Iterator[Finding]:
        yield from self.unpinned_actions()
        yield from self.broad_permissions()
        yield from self.untrusted_checkout()
        yield from self.script_injection()
        yield from self.cloud_keys()
        yield from self.missing_timeouts()
        yield from self.missing_permissions()

    def unpinned_actions(self) -> Iterator[Finding]:  # GHA001
        refs = [value(job, "uses") for _, job in self.jobs]
        refs += [value(step, "uses") for _, job in self.jobs for step in self.steps(job)]
        for node in refs:
            ref = text(node).strip()
            if not node or not ref or ref.startswith(("./", "docker://")):
                continue
            action, _, version = ref.partition("@")
            if action.split("/")[0].lower() in FIRST_PARTY_OWNERS or FULL_SHA.fullmatch(version):
                continue
            if action.startswith(SLSA_BUILDERS) and RELEASE_TAG.fullmatch(version):
                continue
            yield self.finding(
                "GHA001",
                line_of(node),
                f"`{ref}` is not pinned to a full commit SHA; a moved tag can run new code "
                "with this job's secrets.",
                f"Pin it: `{action}@<40-character commit SHA>  # {version or 'version'}`.",
            )

    def broad_permissions(self) -> Iterator[Finding]:  # GHA002
        top = value(self.root, "permissions")
        nodes = [top] + [value(job, "permissions") for _, job in self.jobs]
        for node in nodes:
            if node is not None and text(node).strip() == "write-all":
                yield self.finding(
                    "GHA002",
                    line_of(node),
                    "`permissions: write-all` gives every step write access to the repository.",
                    "List only the scopes the jobs need, for example `contents: read`.",
                )
        for scope, (key, level) in entries(top).items():
            if scope in BROAD_WRITE_SCOPES and text(level).strip() == "write":
                yield self.finding(
                    "GHA002",
                    line_of(key),
                    f"`{scope}: write` at workflow level applies to every job.",
                    f"Grant `{scope}: write` only in the job that needs it.",
                )

    def triggers(self) -> set[str]:
        node = value(self.root, "on")
        if isinstance(node, ScalarNode):
            return {node.value}
        if isinstance(node, SequenceNode):
            return {text(n) for n in node.value}
        return set(entries(node))

    def untrusted_checkout(self) -> Iterator[Finding]:  # GHA003
        if "pull_request_target" not in self.triggers():
            return
        for _, job in self.jobs:
            for step in self.steps(job):
                uses = text(value(step, "uses")).lower()
                with_ = value(step, "with")
                candidates = []
                if uses.startswith("actions/checkout"):
                    candidates = [value(with_, "ref"), value(with_, "repository")]
                candidates.append(value(step, "run"))
                hit = next((n for n in candidates if n and PR_HEAD.search(text(n))), None)
                if hit:
                    yield self.finding(
                        "GHA003",
                        self.line_matching(hit, PR_HEAD),
                        "`pull_request_target` runs with secrets and a write token, and this "
                        "step checks out the pull request's untrusted code.",
                        "Use `pull_request` for building untrusted code, or never check out "
                        "the head ref in a `pull_request_target` workflow.",
                    )

    def script_injection(self) -> Iterator[Finding]:  # GHA004
        for _, job in self.jobs:
            for step in self.steps(job):
                scripts = [value(step, "run")]
                if text(value(step, "uses")).lower().startswith("actions/github-script"):
                    scripts.append(value(value(step, "with"), "script"))
                for node in scripts:
                    if node is None:
                        continue
                    for number in self.node_lines(node):
                        for expr in EXPRESSION.findall(self.lines[number - 1]):
                            if UNTRUSTED.search(expr):
                                yield self.finding(
                                    "GHA004",
                                    number,
                                    f"`${{{{{expr}}}}}` is pasted into a script; whoever "
                                    "opens the issue or pull request controls this text.",
                                    "Pass it through an environment variable: "
                                    f'`env: VALUE: ${{{{{expr}}}}}`, then use `"$VALUE"`.',
                                )
                                break

    def cloud_keys(self) -> Iterator[Finding]:  # GHA005
        envs = [value(self.root, "env")] + [value(job, "env") for _, job in self.jobs]
        mappings: list[tuple[Node | None, set[str]]] = [(env, CLOUD_KEY_ENV) for env in envs]
        for _, job in self.jobs:
            for step in self.steps(job):
                mappings += [(value(step, "env"), CLOUD_KEY_ENV)]
                mappings += [(value(step, "with"), CLOUD_KEY_INPUTS)]
        for mapping, names in mappings:
            for name, (key, val) in entries(mapping).items():
                if name in names and "secrets." in text(val):
                    yield self.finding(
                        "GHA005",
                        line_of(key),
                        f"`{name}` passes a long-lived cloud credential from secrets.",
                        "Use the cloud's OIDC login (`permissions: id-token: write` and a "
                        "role or workload identity) so no static key is stored.",
                    )
                    break  # one finding per block: the key ID and secret are one problem

    def missing_timeouts(self) -> Iterator[Finding]:  # GHA006
        for key, job in self.jobs:
            # Jobs that call a reusable workflow may not set timeout-minutes.
            if value(job, "uses") is None and value(job, "timeout-minutes") is None:
                yield self.finding(
                    "GHA006",
                    line_of(key),
                    f"Job `{key.value}` has no `timeout-minutes`; a hung run lasts 6 hours.",
                    "Add `timeout-minutes:` with a little more than the job's usual time.",
                )

    def missing_permissions(self) -> Iterator[Finding]:  # GHA007
        if value(self.root, "permissions") is not None:
            return
        if self.jobs and all(value(job, "permissions") is not None for _, job in self.jobs):
            return
        first_key = self.root.value[0][0] if self.root.value else self.root
        yield self.finding(
            "GHA007",
            line_of(first_key),
            "No `permissions` block: the token gets the repository's default, which is "
            "read-write in many older repositories.",
            "Add `permissions: contents: read` at the top and widen per job when needed.",
        )

    def node_lines(self, node: Node) -> range:
        """1-based file lines a scalar spans (a block scalar starts on the line after `|`)."""
        first, end = node.start_mark.line, node.end_mark
        # A block scalar ends at the next line's indentation; that line is not part of it.
        ends_inside = end.line < len(self.lines) and self.lines[end.line][: end.column].strip()
        last = end.line if ends_inside else end.line - 1
        return range(first + 1, min(last, len(self.lines) - 1) + 2)

    def line_matching(self, node: Node, pattern: re.Pattern[str]) -> int:
        return next(
            (n for n in self.node_lines(node) if pattern.search(self.lines[n - 1])),
            line_of(node),
        )
