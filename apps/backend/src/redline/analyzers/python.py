"""PY001-PY004: Python files (ADR-003).

The file is only parsed with `ast.parse` into a syntax tree; it is never compiled to code,
imported or run. Calls are matched by their qualified name after resolving the file's import
aliases (`import subprocess as sp`, `from yaml import load`). Names rebound locally are not
tracked, so a local function named `eval` would still count as the builtin.
"""

import ast
from collections.abc import Iterator

from redline.analysis import Finding, SourceFile

SUBPROCESS_CALLS = {
    "subprocess.run",
    "subprocess.call",
    "subprocess.check_call",
    "subprocess.check_output",
    "subprocess.Popen",
}
YAML_LOADS = {"yaml.load", "yaml.load_all"}
YAML_UNSAFE = {"yaml.unsafe_load", "yaml.unsafe_load_all"}
SAFE_LOADERS = {"SafeLoader", "CSafeLoader", "BaseLoader", "CBaseLoader"}
PICKLE_LOADS = {
    "pickle.load",
    "pickle.loads",
    "pickle.Unpickler",
    "_pickle.load",
    "_pickle.loads",
    "_pickle.Unpickler",
}
HTTP_LIBRARIES = ("requests.", "httpx.")
# Methods of a requests Session or httpx Client created elsewhere in the file.
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "request", "stream"}
UNVERIFIED_CONTEXT = "ssl._create_unverified_context"
CERT_NONE = "ssl.CERT_NONE"


class PythonAnalyzer:
    name = "python"
    rules = frozenset({"PY001", "PY002", "PY003", "PY004"})

    def analyze(self, file: SourceFile) -> list[Finding]:
        if file.content is None:
            return []
        try:
            tree = ast.parse(file.content, filename=file.path)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return []  # not valid Python 3 (or too deeply nested): nothing to judge
        return list(_Review(file.path, tree).findings())


class _Review:
    def __init__(self, path: str, tree: ast.Module) -> None:
        self.path, self.tree = path, tree
        self.aliases: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for name in node.names:
                    local = name.asname or name.name.split(".")[0]
                    self.aliases[local] = name.name if name.asname else local
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for name in node.names:
                    self.aliases[name.asname or name.name] = f"{node.module}.{name.name}"

    def qualname(self, node: ast.expr) -> str | None:
        """`sp.run` -> `subprocess.run` after `import subprocess as sp`; None if not a name."""
        parts: list[str] = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        parts.append(self.aliases.get(node.id, node.id))
        return ".".join(reversed(parts))

    def finding(self, rule: str, node: ast.AST, message: str, suggestion: str) -> Finding:
        return Finding.of(rule, self.path, getattr(node, "lineno", 1), message, suggestion)

    def findings(self) -> Iterator[Finding]:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                name = self.qualname(node.func)
                yield from self.dynamic_eval(node, name)
                yield from self.shell(node, name)
                yield from self.unsafe_load(node, name)
                yield from self.no_verify(node, name)
            elif isinstance(node, ast.Attribute | ast.Name):
                yield from self.unverified_context(node)
            elif isinstance(node, ast.Assign):
                yield from self.cert_none(node)

    @staticmethod
    def keyword(call: ast.Call, name: str) -> ast.keyword | None:
        return next((k for k in call.keywords if k.arg == name), None)

    @staticmethod
    def is_constant(node: ast.expr | None, *values: object) -> bool:
        return isinstance(node, ast.Constant) and any(
            node.value is v or (type(node.value) is type(v) and node.value == v) for v in values
        )

    # PY001 -------------------------------------------------------------------------------
    def dynamic_eval(self, call: ast.Call, name: str | None) -> Iterator[Finding]:
        if name in ("eval", "exec", "builtins.eval", "builtins.exec") and call.args:
            code = call.args[0]
            if not (isinstance(code, ast.Constant) and isinstance(code.value, str | bytes)):
                short = name.rsplit(".", 1)[-1]
                yield self.finding(
                    "PY001",
                    call,
                    f"`{short}` runs code built at run time.",
                    "Use `ast.literal_eval` for data, or a lookup table of "
                    "allowed functions instead of running code.",
                )

    # PY002 -------------------------------------------------------------------------------
    def shell(self, call: ast.Call, name: str | None) -> Iterator[Finding]:
        if name not in SUBPROCESS_CALLS:
            return
        shell = self.keyword(call, "shell")
        if shell and self.literal_true(shell.value):
            yield self.finding(
                "PY002",
                shell,
                f"`{name}` with `shell=True`.",
                "Pass the command as a list of arguments without `shell=True`; "
                "if a shell is unavoidable, quote input with `shlex.quote`.",
            )

    @staticmethod
    def literal_true(value: ast.expr) -> bool:
        """A literal that is true: `True`, `1`, `"yes"`, or a non-empty list, tuple, set or dict.
        A name or call is unknown and not reported (P8-01: precision over recall)."""
        if isinstance(value, ast.Constant):
            return bool(value.value)
        if isinstance(value, ast.List | ast.Tuple | ast.Set):
            return bool(value.elts)
        return isinstance(value, ast.Dict) and bool(value.keys)

    # PY003 -------------------------------------------------------------------------------
    def unsafe_load(self, call: ast.Call, name: str | None) -> Iterator[Finding]:
        if name in YAML_LOADS:
            loader = self.keyword(call, "Loader")
            value = loader.value if loader else (call.args[1] if len(call.args) > 1 else None)
            loader_name = self.qualname(value) if value is not None else None
            if loader_name is None or loader_name.rsplit(".", 1)[-1] not in SAFE_LOADERS:
                yield self.finding(
                    "PY003",
                    loader or call,
                    f"`{name}` without a safe loader can build arbitrary objects.",
                    "Use `yaml.safe_load`, or `Loader=yaml.SafeLoader`.",
                )
        elif name in YAML_UNSAFE or name in PICKLE_LOADS:
            yield self.finding(
                "PY003",
                call,
                f"`{name}` runs code embedded in the data it loads.",
                "Never load untrusted data this way; use JSON or "
                "`yaml.safe_load` for data exchange.",
            )

    # PY004 -------------------------------------------------------------------------------
    def no_verify(self, call: ast.Call, name: str | None) -> Iterator[Finding]:
        cert_reqs = self.keyword(call, "cert_reqs")  # ssl.wrap_socket, urllib3 pools
        if cert_reqs and self.qualname(cert_reqs.value) == CERT_NONE:
            yield self.cert_none_finding(cert_reqs)
        verify = self.keyword(call, "verify")
        if verify is None or not self.is_constant(verify.value, False):
            return
        method = name.rsplit(".", 1)[-1] if name else None
        if (name and name.startswith(HTTP_LIBRARIES)) or method in HTTP_METHODS:
            yield self.finding(
                "PY004",
                verify,
                "TLS certificate verification is turned off (`verify=False`).",
                "Remove `verify=False`; for a private CA pass its bundle path as `verify=`.",
            )

    def unverified_context(self, node: ast.Attribute | ast.Name) -> Iterator[Finding]:
        if isinstance(node.ctx, ast.Load) and self.qualname(node) == UNVERIFIED_CONTEXT:
            yield self.finding(
                "PY004",
                node,
                "An unverified SSL context skips certificate checks.",
                "Use `ssl.create_default_context()`.",
            )

    def cert_none(self, assign: ast.Assign) -> Iterator[Finding]:
        if self.qualname(assign.value) == CERT_NONE or (
            any(isinstance(t, ast.Attribute) and t.attr == "check_hostname" for t in assign.targets)
            and self.is_constant(assign.value, False)
        ):
            yield self.cert_none_finding(assign)

    def cert_none_finding(self, node: ast.AST) -> Finding:
        return self.finding(
            "PY004",
            node,
            "SSL certificate or host name checks are turned off.",
            "Keep `verify_mode = ssl.CERT_REQUIRED` and `check_hostname = True`.",
        )
