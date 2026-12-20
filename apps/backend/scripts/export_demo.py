"""Write the static demo's reviews (P8-06): the real analyzers and summary run on sandbox/demos.

uv run python scripts/export_demo.py          # write apps/dashboard/src/data/demo-reviews.json
uv run python scripts/export_demo.py --check  # exit 1 if the file is out of date (CI)

Each demo folder is one pull request in redline-sandbox, with its files at the repository root.
No network and no credentials: the diff is built from the files, as if each was newly added.
"""

import json
import sys
from pathlib import Path

from redline.analyzers.secrets import mask_secrets
from redline.comments import place_comments
from redline.config import load_config
from redline.pr_files import ChangedFile
from redline.review import MAX_FINDINGS, analyze_pull_request
from redline.summary import render

ROOT = Path(__file__).resolve().parents[3]
DEMOS = ROOT / "sandbox" / "demos"
TARGET = ROOT / "apps" / "dashboard" / "src" / "data" / "demo-reviews.json"
SANDBOX_PRS = {"terraform-network": 8, "iam-policy": 9, "workflow": 10, "dockerfile": 11}


def demo(folder: str) -> dict[str, object]:
    files, contents = [], {}
    for file in sorted(p for p in (DEMOS / folder).rglob("*") if p.is_file()):
        path = file.relative_to(DEMOS / folder).as_posix()
        lines = file.read_text(encoding="utf-8").splitlines()
        patch = f"@@ -0,0 +1,{len(lines)} @@\n" + "\n".join(f"+{line}" for line in lines)
        files.append(ChangedFile(path, "added", len(lines), 0, patch))
        contents[path] = "\n".join(lines) + "\n"
    result = analyze_pull_request(files, contents, load_config(None))
    inline, unplaced = place_comments(result.findings[:MAX_FINDINGS], result.diffs)
    return {
        "folder": folder,
        "pr": SANDBOX_PRS[folder],
        "files": [
            {
                "path": changed.filename,
                # Masked like the dashboard's code context: the fake keys stay out of the bundle.
                "lines": [mask_secrets(line) for line in contents[changed.filename].splitlines()],
                "comments": [
                    {
                        "line": f.line,
                        "rule": f.rule_id,
                        "severity": f.severity,
                        "message": f.message,
                        "suggestion": f.suggestion,
                    }
                    for f in inline
                    if f.path == changed.filename
                ],
            }
            for changed in files
        ],
        "summary": render(result.findings, len(inline), unplaced, result.skipped, result.config),
    }


def main() -> int:
    data = json.dumps([demo(folder) for folder in SANDBOX_PRS], indent=2, ensure_ascii=False)
    data += "\n"
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != data:
            print(f"{TARGET.name} is out of date: run scripts/export_demo.py", file=sys.stderr)
            return 1
        return 0
    TARGET.write_text(data, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
