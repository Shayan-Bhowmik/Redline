"""DKR001-DKR004: Dockerfiles (ADR-003).

A small line parser: instructions joined across escaped line ends, comments dropped, BuildKit
heredoc bodies kept for RUN. Each instruction keeps a map from text offset to file line, so a
finding lands on the physical line of the problem. Nothing in the file is ever executed.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from redline.analysis import Finding, SourceFile
from redline.analyzers.secrets import NAME_PATTERN, is_placeholder, redact

ESCAPE_DIRECTIVE = re.compile(r"#\s*escape\s*=\s*([\\`])\s*$", re.IGNORECASE)
DIRECTIVE = re.compile(r"#\s*[a-z]+\s*=", re.IGNORECASE)
HEREDOC = re.compile(r"<<-?\s*([\"']?)([A-Za-z_]\w*)\1")
ROOT_USERS = {"root", "0"}
NON_ROOT_IMAGE = re.compile(r"nonroot|rootless", re.IGNORECASE)
SHELL = r"(?:sudo\s+(?:-\S+\s+)*)?(?:/usr)?(?:/bin/)?(?:ba|z|da|k)?sh\b"
# Interpreters run a script from stdin like a shell when called bare or with `-` (P8-01);
# `python3 -m json.tool` or `node script.js` only read the download as data.
INTERPRETER = (
    r"(?:sudo\s+(?:-\S+\s+)*)?(?:/usr)?(?:/local)?(?:/bin/)?(?:python[\d.]*|perl|ruby|node)\b"
    r"(?:\s+-(?=\s|$)|\s*(?=$|[;&|)]))"
)
PIPED_INSTALLER = re.compile(
    rf"\b(?:curl|wget)\b[^|;&]*\|\s*(?:{SHELL}|{INTERPRETER})"  # curl ... | sh, | python3
    rf"|{SHELL}[^|;&]*?(?:<\(|\$\()\s*(?:curl|wget)\b"  # bash <(curl ...), sh -c "$(curl ...)"
)
SECRET_NAME = re.compile(rf"(?i){NAME_PATTERN}")
NOT_A_VALUE = ("_FILE", "_PATH", "_DIR", "_NAME", "_ID", "_LENGTH", "_ENABLED")
HARMLESS_VALUES = {"true", "false", "yes", "no", "on", "off", ""}
KEY_VALUE = re.compile(r"""([A-Za-z_][\w.-]*)=("(?:[^"\\]|\\.)*"|'[^']*'|[^\s"']*)""")


@dataclass
class Instruction:
    keyword: str
    text: str  # arguments, physical lines joined by "\n"
    lines: list[int] = field(default_factory=list)  # file line of each physical line in text

    def line_at(self, offset: int) -> int:
        return self.lines[self.text.count("\n", 0, offset)]


def parse(source: str) -> list[Instruction]:
    rows = source.replace("\r\n", "\n").split("\n")
    escape = "\\"
    for row in rows:  # parser directives: only comments at the very top
        if not DIRECTIVE.match(row.strip()):
            break
        if match := ESCAPE_DIRECTIVE.match(row.strip()):
            escape = match[1]
    instructions: list[Instruction] = []
    i = 0
    while i < len(rows):
        row = rows[i].strip()
        i += 1
        if not row or row.startswith("#"):
            continue
        keyword, _, rest = row.partition(" ")
        parts, lines = [rest], [i]
        while parts[-1].rstrip().endswith(escape) and i < len(rows):
            parts[-1] = parts[-1].rstrip()[: -len(escape)]
            while i < len(rows) and (not rows[i].strip() or rows[i].strip().startswith("#")):
                i += 1  # comment and blank lines inside a continued instruction are dropped
            if i < len(rows):
                parts.append(rows[i].strip())
                lines.append(i + 1)
                i += 1
        keyword = keyword.upper()
        for match in HEREDOC.finditer("\n".join(parts)):
            delimiter = match[2]
            while i < len(rows) and rows[i].strip() != delimiter:
                if keyword == "RUN":  # a heredoc's body is a script only for RUN
                    # In a script a line end separates commands; ";" says so to the patterns
                    # below, which otherwise read across the line ends of continued lines.
                    parts.append(";" + rows[i].strip())
                    lines.append(i + 1)
                i += 1
            i += 1
        instructions.append(Instruction(keyword, "\n".join(parts), lines))
    return instructions


@dataclass
class Stage:
    start: Instruction
    image: str
    alias: str | None
    user: Instruction | None = None  # last USER of the stage


class DockerfileAnalyzer:
    name = "dockerfile"
    rules = frozenset({"DKR001", "DKR002", "DKR003", "DKR004"})

    def analyze(self, file: SourceFile) -> list[Finding]:
        if file.content is None:
            return []
        return list(_Review(file.path, parse(file.content)).findings())


class _Review:
    def __init__(self, path: str, instructions: list[Instruction]) -> None:
        self.path, self.instructions = path, instructions
        self.stages: list[Stage] = []
        for ins in instructions:
            if ins.keyword == "FROM":
                words = [w for w in ins.text.split() if not w.startswith("--")]
                alias = words[2].lower() if len(words) >= 3 and words[1].lower() == "as" else None
                self.stages.append(Stage(ins, words[0] if words else "", alias))
            elif ins.keyword == "USER" and self.stages:
                self.stages[-1].user = ins

    def finding(self, rule: str, line: int, message: str, suggestion: str) -> Finding:
        return Finding.of(rule, self.path, line, message, suggestion)

    def findings(self) -> Iterator[Finding]:
        yield from self.root_user()
        yield from self.unpinned_bases()
        for ins in self.instructions:
            yield from self.remote_content(ins)
            yield from self.secrets(ins)

    def parent(self, stage: Stage) -> Stage | None:
        earlier = self.stages[: self.stages.index(stage)]
        return next((s for s in reversed(earlier) if s.alias == stage.image.lower()), None)

    # DKR001 ------------------------------------------------------------------------------
    def root_user(self) -> Iterator[Finding]:
        if not self.stages:
            return
        final = self.stages[-1]
        stage: Stage | None = final
        while stage is not None and stage.user is None:  # USER carries over from a parent stage
            if NON_ROOT_IMAGE.search(stage.image):
                return  # e.g. distroless :nonroot images set a non-root user themselves
            stage = self.parent(stage)
        if stage is None or stage.user is None:
            yield self.finding(
                "DKR001",
                final.start.lines[0],
                "The final stage sets no `USER`, so the container runs as root.",
                "Create an unprivileged user and add `USER <name>` before the entrypoint.",
            )
        elif stage.user.text.split(":")[0].strip().lower() in ROOT_USERS:
            yield self.finding(
                "DKR001",
                stage.user.lines[0],
                "The container runs as root (`USER root`).",
                "Switch to an unprivileged user for the final stage.",
            )

    # DKR002 ------------------------------------------------------------------------------
    def unpinned_bases(self) -> Iterator[Finding]:
        for stage in self.stages:
            image = stage.image
            if (
                not image
                or image.lower() == "scratch"
                or "$" in image
                or "@" in image
                or self.parent(stage)
            ):
                continue  # scratch, a build argument, a digest, or an earlier stage
            tag = image.split("@")[0].rsplit("/", 1)[-1].partition(":")[2]
            if tag in ("", "latest"):
                what = "`:latest`" if tag else "no tag"
                yield self.finding(
                    "DKR002",
                    stage.start.lines[0],
                    f"Base image `{image}` uses {what}.",
                    "Pin a version tag, or better a digest (`image:1.2.3@sha256:...`).",
                )

    # DKR003 ------------------------------------------------------------------------------
    def remote_content(self, ins: Instruction) -> Iterator[Finding]:
        if ins.keyword == "ADD" and "--checksum=" not in ins.text:
            for match in re.finditer(r"(?<!\S)(https?://\S+)", ins.text):
                yield self.finding(
                    "DKR003",
                    ins.line_at(match.start()),
                    "`ADD` downloads remote content without verifying it.",
                    "Download with `curl` and check a known SHA-256, or use "
                    "`ADD --checksum=sha256:...`.",
                )
                return
        elif ins.keyword == "RUN":
            for match in PIPED_INSTALLER.finditer(ins.text):
                yield self.finding(
                    "DKR003",
                    ins.line_at(match.start()),
                    "A downloaded script is piped straight into a shell.",
                    "Download the script, verify its checksum or signature, then run it.",
                )

    # DKR004 ------------------------------------------------------------------------------
    def secrets(self, ins: Instruction) -> Iterator[Finding]:
        if ins.keyword not in ("ENV", "ARG"):
            return
        pairs = [(m[1], m[2], m.start()) for m in KEY_VALUE.finditer(ins.text)]
        first = ins.text.split(maxsplit=1)
        if ins.keyword == "ENV" and len(first) == 2 and "=" not in first[0]:
            pairs = [(first[0], first[1], 0)]  # legacy form: ENV NAME value with spaces
        for name, raw, offset in pairs:
            value = raw[1:-1] if raw[:1] in "\"'" and raw[-1:] == raw[:1] else raw
            if (
                SECRET_NAME.fullmatch(name)
                and not name.upper().endswith(NOT_A_VALUE)
                and value.lower() not in HARMLESS_VALUES
                and not value.isdigit()
                and not value.startswith("$")
                and len(value) >= 4
                and not is_placeholder(value)
            ):
                yield self.finding(
                    "DKR004",
                    ins.line_at(offset),
                    f"`{ins.keyword} {name}` holds a literal secret: "
                    f"{redact(value)}. It stays in the image's layers and "
                    "history.",
                    "Pass it at build time with `RUN --mount=type=secret`, or at "
                    "run time, and rotate the exposed value.",
                )
