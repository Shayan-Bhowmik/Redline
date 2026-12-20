"""P8-06: the static demo shows what the analyzers say about sandbox/demos today."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_demo.py"


def test_committed_demo_is_up_to_date() -> None:
    result = subprocess.run(  # noqa: S603 - our own script with fixed arguments
        [sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr + "\nrun: uv run python scripts/export_demo.py"
