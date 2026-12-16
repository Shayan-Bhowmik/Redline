"""SEC001-SEC004: secrets in added lines of any text file (ADR-003)."""

import math
import re
from collections import Counter

from redline.analysis import Finding, SourceFile
from redline.diff import parse_patch

AWS_KEY_ID = re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])")
PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
GITHUB_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9_.\-]{30,}|github_pat_[A-Za-z0-9_]{30,})"
)
# A secret-like name, then an assignment, then a value. Bounded repeats keep matching linear.
NAME_PATTERN = (
    r"[\w.-]{0,40}?(?:password|passwd|pwd|secret|token|api[_-]?key|apikey"
    r"|access[_-]?key|private[_-]?key|credential)[\w.-]{0,40}"
)
ASSIGNMENT = re.compile(
    rf"(?i)(?<![\w.-])({NAME_PATTERN})[\"']?\s*(?::=|=>|:|=)(?!=)\s*"
    r"(?:\"([^\"\n]*)\"|'([^'\n]*)'|([^\s\"'#,;)]+))"
)
REFERENCE = re.compile(r"[A-Za-z_]\w*(?:\.[\w-]+)+")  # var.db_password, secrets.TOKEN

ALLOW_MARKER = "redline:allow-secret"
PLACEHOLDERS = (
    "example",
    "placeholder",
    "changeme",
    "dummy",
    "redacted",
    "xxxx",
    "your_",
    "your-",
    "***",
    "<",
    "${",
    "{{",
    "$(",
)
MIN_LENGTH = 16
MIN_ENTROPY = 3.5  # bits per character


def redact(secret: str) -> str:
    """Never the whole value: its first 4 characters and its length."""
    return f"{secret[:4]}… ({len(secret)} characters)"


def entropy(value: str) -> float:
    counts = Counter(value)
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def is_placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(p in lowered for p in PLACEHOLDERS) or len(set(value)) <= 2


def looks_secret(value: str, quoted: bool) -> bool:
    if len(value) < MIN_LENGTH or entropy(value) < MIN_ENTROPY or is_placeholder(value):
        return False
    if any(c.isspace() for c in value) or value.startswith(("http://", "https://", "/", "./")):
        return False  # prose, URLs and paths
    # Unquoted values are often code: a call, an index, a variable or attribute reference.
    return quoted or not (
        value.startswith(("$", "%")) or any(c in value for c in "([{") or REFERENCE.fullmatch(value)
    )


# For code shown in the dashboard: long values with letters and digits (keys, tokens, hashes),
# and whole base64 lines (the body of a private key).
TOKEN = re.compile(rf"[\w+=.\-]{{{MIN_LENGTH},}}")
BASE64_LINE = re.compile(r"\s*[A-Za-z0-9+/]{40,}={0,2}\s*")


def mask_secrets(line: str) -> str:
    """A line of code safe to show: values the analyzer flags, any other long high-entropy value
    with letters and digits, and base64 lines are redacted. Errs toward masking (hashes too)."""
    if BASE64_LINE.fullmatch(line):
        return redact(line.strip())
    for match in ASSIGNMENT.finditer(line):
        value = match[2] or match[3] or match[4] or ""
        if looks_secret(value, quoted=match[4] is None):
            line = line.replace(value, redact(value))

    def token(match: re.Match[str]) -> str:
        value = match[0]
        mixed = any(c.isdigit() for c in value) and any(c.isalpha() for c in value)
        risky = mixed and entropy(value) >= MIN_ENTROPY and not is_placeholder(value)
        return redact(value) if risky else value

    return TOKEN.sub(token, line)


class SecretsAnalyzer:
    name = "secrets"
    rules = frozenset({"SEC001", "SEC002", "SEC003", "SEC004"})

    def analyze(self, file: SourceFile) -> list[Finding]:
        findings: list[Finding] = []
        for hunk in parse_patch(file.patch).hunks:
            for line in hunk.lines:
                if line.kind == "add" and line.new_line and ALLOW_MARKER not in line.text:
                    findings += self._scan(file.path, line.new_line, line.text)
        return findings

    def _scan(self, path: str, number: int, text: str) -> list[Finding]:
        found: list[Finding] = []
        if (key := AWS_KEY_ID.search(text)) and not is_placeholder(key[0]):
            found.append(
                Finding.of(
                    "SEC001",
                    path,
                    number,
                    f"AWS access key ID {redact(key[0])} added.",
                    "Deactivate this key in AWS IAM now, then use OIDC or a secrets manager "
                    "instead of a key in the repository.",
                )
            )
        if block := PRIVATE_KEY.search(text):
            found.append(
                Finding.of(
                    "SEC002",
                    path,
                    number,
                    f"Private key block `{block[0]}` added.",
                    "Treat the key as compromised: replace it, and keep keys in a secrets manager.",
                )
            )
        if (token := GITHUB_TOKEN.search(text)) and not is_placeholder(token[0]):
            found.append(
                Finding.of(
                    "SEC003",
                    path,
                    number,
                    f"GitHub token {redact(token[0])} added.",
                    "Revoke the token in GitHub settings now, then pass it through a secret.",
                )
            )
        for match in ASSIGNMENT.finditer(text):
            name, value = match[1], match[2] or match[3] or match[4] or ""
            if looks_secret(value, quoted=match[4] is None):
                found.append(
                    Finding.of(
                        "SEC004",
                        path,
                        number,
                        f"High-entropy value assigned to `{name}`: {redact(value)}.",
                        "Move the value to a secret store or environment variable and rotate it.",
                    )
                )
                break  # one SEC004 per line is enough
        return found
