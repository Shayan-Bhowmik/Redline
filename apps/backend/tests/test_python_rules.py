"""PY001-PY004 fixtures, and proof that analyzed code is never run. Bad fixtures mark every
line that must be reported with `# expect PY00x`; the test requires exactly those lines."""

import ast
import builtins
import re
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import redline.analyzers.python as python_analyzer
from redline.analysis import Registry, RuleSettings, SourceFile
from redline.analyzers.python import PythonAnalyzer

PATH = "app/service.py"


def findings(src: str) -> set[tuple[str, int]]:
    return {(f.rule_id, f.line) for f in PythonAnalyzer().analyze(SourceFile(PATH, None, src))}


def marked(src: str) -> set[tuple[str, int]]:
    return {
        (rule, n)
        for n, line in enumerate(src.split("\n"), start=1)
        for rule in re.findall(r"expect (PY00\d)", line)
    }


def py(text: str) -> str:
    return dedent(text).lstrip("\n")


BAD = {
    "PY001 eval and exec on dynamic input": py("""
        import builtins

        def handle(request, template):
            total = eval(request.args["expr"])  # expect PY001
            exec(f"x = {total}")  # expect PY001
            exec(compile(template, "t", "exec"))  # expect PY001
            return builtins.eval(request.body)  # expect PY001
    """),
    "PY002 subprocess with shell=True": py("""
        import subprocess
        import subprocess as sp
        from subprocess import Popen, check_output

        def run(name):
            subprocess.run("ls " + name, shell=True)  # expect PY002
            sp.call(f"rm -rf {name}", shell=1)  # expect PY002
            Popen(name, shell=True)  # expect PY002
            return check_output(
                "cat " + name,
                shell=True,  # expect PY002
            )
    """),
    "PY003 unsafe YAML and pickle": py("""
        import pickle
        import yaml
        from yaml import load
        import pickle as pk

        def read(stream, blob):
            a = yaml.load(stream)  # expect PY003
            b = yaml.load(stream, Loader=yaml.FullLoader)  # expect PY003
            c = load(stream, yaml.UnsafeLoader)  # expect PY003
            d = list(yaml.load_all(stream, Loader=yaml.Loader))  # expect PY003
            e = yaml.unsafe_load(stream)  # expect PY003
            f = pickle.loads(blob)  # expect PY003
            g = pk.load(stream)  # expect PY003
            return a, b, c, d, e, f, g
    """),
    "PY004 disabled TLS verification": py("""
        import ssl
        import httpx
        import requests
        from ssl import _create_unverified_context

        requests.get("https://internal", verify=False)  # expect PY004
        client = httpx.Client(verify=False)  # expect PY004
        session = requests.Session()
        session.post(
            "https://internal",
            verify=False,  # expect PY004
        )
        ctx = ssl._create_unverified_context()  # expect PY004
        ssl._create_default_https_context = _create_unverified_context  # expect PY004
        ctx2 = ssl.create_default_context()
        ctx2.check_hostname = False  # expect PY004
        ctx2.verify_mode = ssl.CERT_NONE  # expect PY004
        sock = ssl.wrap_socket(None, cert_reqs=ssl.CERT_NONE)  # expect PY004
    """),
}

GOOD = py("""
    import ast
    import json
    import pickle
    import shlex
    import ssl
    import subprocess

    import httpx
    import requests
    import yaml

    def safe(stream, user_input, flag):
        value = ast.literal_eval(user_input)
        eval("1 + 1")
        exec("x = 1")
        model.eval()
        subprocess.run(["ls", user_input], check=True)
        subprocess.run("ls", shell=False)
        subprocess.run(shlex.split(user_input), shell=flag)
        os.system("echo not-subprocess")
        a = yaml.safe_load(stream)
        b = yaml.load(stream, Loader=yaml.SafeLoader)
        c = yaml.load(stream, yaml.CSafeLoader)
        d = json.loads(stream)
        e = pickle.dumps(value)
        requests.get("https://example.com", verify=True)
        requests.get("https://internal", verify="/etc/ssl/internal-ca.pem")
        httpx.get("https://example.com", timeout=5)
        ctx = ssl.create_default_context()
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        if ctx.verify_mode == ssl.CERT_NONE:
            raise RuntimeError("unverified")
        form.validate(verify=False)
        return a, b, c, d, e
""")


@pytest.mark.parametrize("src", BAD.values(), ids=BAD.keys())
def test_bad_fixture_reports_exactly_the_marked_lines(src: str) -> None:
    assert marked(src), "fixture has no expectations"
    assert findings(src) == marked(src)


def test_good_fixture_is_clean() -> None:
    assert findings(GOOD) == set()


@pytest.mark.parametrize(
    "content",
    [None, "def broken(:\n", "print 'python 2'\n", "x = '\x00'", "(" * 500 + ")" * 500, ""],
)
def test_invalid_or_missing_source_gives_no_findings(content: str | None) -> None:
    assert PythonAnalyzer().analyze(SourceFile(PATH, None, content)) == []


def test_analyzed_code_is_never_run(tmp_path: Path) -> None:
    sentinel = tmp_path / "ran.txt"
    src = py(f"""
        import os
        import redline_fixture_module_that_must_never_load
        open({str(sentinel)!r}, "w").write("executed")
        eval(input())
        os._exit(1)
        raise SystemExit(1)
    """)
    real_import = builtins.__import__
    calls: list[str] = []

    def guarded_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "redline_fixture_module_that_must_never_load":
            calls.append("import")
        return real_import(name, *args, **kwargs)

    def forbidden(*args: object, **kwargs: object) -> None:
        calls.append("exec or eval")

    with pytest.MonkeyPatch.context() as patch:  # always undone, even if analyze fails
        patch.setattr(builtins, "__import__", guarded_import)
        patch.setattr(builtins, "exec", forbidden)
        patch.setattr(builtins, "eval", forbidden)
        result = PythonAnalyzer().analyze(SourceFile(PATH, None, src))
    assert calls == []
    assert not sentinel.exists()
    assert {f.rule_id for f in result} == {"PY001"}


def test_analyzer_source_has_no_way_to_run_code() -> None:
    tree = ast.parse(Path(python_analyzer.__file__).read_text(encoding="utf-8"))
    called = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in (
            node.names if isinstance(node, ast.Import) else [ast.alias(node.module or "")]
        )
    }
    assert not called & {"eval", "exec", "compile", "__import__"}
    assert not imported & {"importlib", "runpy", "subprocess", "os"}


@settings(max_examples=300, deadline=None)
@given(
    text=st.text(
        alphabet="eval(exec)yaml.load pickle shell=True verify=False\n :#'\"", max_size=200
    )
)
def test_arbitrary_text_never_crashes(text: str) -> None:
    PythonAnalyzer().analyze(SourceFile(PATH, None, text))


def test_registry_runs_it_on_python_files_only() -> None:
    registry = Registry()
    registry.register(PythonAnalyzer())
    src = BAD["PY003 unsafe YAML and pickle"]
    assert len(registry.run(SourceFile(PATH, None, src), RuleSettings())) == 7
    assert registry.run(SourceFile("docs/notes.md", None, src), RuleSettings()) == []


def test_py002_truthy_literal_containers_and_unpickler() -> None:
    """P8-01 tuning: non-empty literal containers enable the shell; names stay unknown."""
    src = py("""
        import pickle, subprocess
        subprocess.call(cmd, shell=[True])  # expect PY002
        subprocess.call(cmd, shell={"a": 1})  # expect PY002
        subprocess.call(cmd, shell=[])
        subprocess.call(cmd, shell={})
        subprocess.call(cmd, shell=flag)
        pickle.Unpickler(f).load()  # expect PY003
    """)
    assert findings(src) == marked(src)
