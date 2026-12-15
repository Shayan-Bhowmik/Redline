"""P4-07: the committed OpenAPI spec matches the API, so the dashboard's generated client does."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_openapi.py"


def test_committed_spec_is_up_to_date() -> None:
    result = subprocess.run(  # noqa: S603 - our own script with fixed arguments
        [sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr + "\nrun: uv run python scripts/export_openapi.py"
