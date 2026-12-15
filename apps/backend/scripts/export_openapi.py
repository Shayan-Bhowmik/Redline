"""Write the API's OpenAPI spec for the dashboard's generated client (FR-28, P4-07).

uv run python scripts/export_openapi.py          # write apps/dashboard/openapi.json
uv run python scripts/export_openapi.py --check  # exit 1 if the file is out of date (CI)
"""

import json
import sys
from pathlib import Path

from redline.main import app

TARGET = Path(__file__).resolve().parents[2] / "dashboard" / "openapi.json"


def main() -> int:
    spec = json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != spec:
            print(f"{TARGET.name} is out of date: run scripts/export_openapi.py", file=sys.stderr)
            return 1
        return 0
    TARGET.write_text(spec, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
