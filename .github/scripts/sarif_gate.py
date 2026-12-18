"""Fail the job when SARIF results reach High severity (P7-06).

CodeQL marks security rules with `security-severity` (0-10; High is 7.0 and up). With --any,
every result fails, which is how secrets from gitleaks are treated (they carry no score).
Usage: python3 sarif_gate.py [--any] FILE.sarif...
"""

import json
import sys
from typing import Any

HIGH = 7.0


def failing(sarif: dict[str, Any], any_result: bool) -> list[str]:
    found = []
    for run in sarif.get("runs", []):
        tool = run["tool"]
        rules = {
            rule["id"]: rule
            for component in [tool["driver"], *tool.get("extensions", [])]
            for rule in component.get("rules", [])
        }
        for result in run.get("results", []):
            if result.get("suppressions"):
                continue
            rule_id = result.get("ruleId", "?")
            score = rules.get(rule_id, {}).get("properties", {}).get("security-severity")
            if any_result or (score is not None and float(score) >= HIGH):
                where = result.get("locations", [{}])[0].get("physicalLocation", {})
                path = where.get("artifactLocation", {}).get("uri", "?")
                line = where.get("region", {}).get("startLine", "?")
                found.append(f"{rule_id} (severity {score or 'n/a'}) at {path}:{line}")
    return found


def main(args: list[str]) -> int:
    any_result = "--any" in args
    found = [
        f
        for path in args
        if path != "--any"
        for f in failing(json.load(open(path, encoding="utf-8")), any_result)
    ]
    for f in found:
        print(f"::error::{f}")
    print(f"{len(found)} finding(s) at or above the threshold")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
