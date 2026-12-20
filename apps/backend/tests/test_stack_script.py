"""P8-07: the local stack script fills only empty local settings, with values the API accepts."""

import importlib.util
import re
from pathlib import Path

from redline import settings

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "stack.py"
spec = importlib.util.spec_from_file_location("stack", SCRIPT)
assert spec and spec.loader
stack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stack)


def _env(text: str) -> dict[str, str]:
    return dict(re.findall(r"^([A-Z_0-9]+)=(.*)$", text, flags=re.MULTILINE))


def test_filled_example_passes_the_startup_checks() -> None:
    text, filled = stack.fill_env(stack.EXAMPLE.read_text(encoding="utf-8"))
    assert set(filled) == set(stack.LOCAL_VALUES)
    env = _env(text)
    assert settings.problems(env) == []
    assert env["POSTGRES_PASSWORD"].isalnum() and len(env["POSTGRES_PASSWORD"]) >= 16


def test_set_values_are_kept() -> None:
    text, filled = stack.fill_env("POSTGRES_PASSWORD=mine\nGITHUB_WEBHOOK_SECRET=\nOTHER=\n")
    assert filled == ["GITHUB_WEBHOOK_SECRET"]
    env = _env(text)
    assert env["POSTGRES_PASSWORD"] == "mine"
    assert len(env["GITHUB_WEBHOOK_SECRET"]) == 64
    assert env["OTHER"] == ""
