"""Lizard cyclomatic complexity analyzer.

Supports: Python, JS/TS, Java, C/C++, C#, Go, Ruby.
"""

import subprocess
from pathlib import Path
from typing import Any, Dict, List

NAME = "lizard"
DESCRIPTION = "Cyclomatic complexity analysis (Python, JS/TS, Java, C/C++, C#, Go, Ruby)"
EXTENSIONS = {".py", ".js", ".ts", ".java", ".c", ".cpp", ".cs", ".go", ".rb"}
DEPS = ["lizard"]


def available() -> bool:
    """Check if lizard CLI is installed."""
    try:
        subprocess.run(["lizard", "--version"], capture_output=True, check=False)
        return True
    except FileNotFoundError:
        return False


def run(files: List[str], commit_sha: str, repo_root: Path) -> Dict[str, Any]:
    """Run lizard on the given files."""
    abs_files = [str(repo_root / f) for f in files]
    root_prefix = str(repo_root)
    if not root_prefix.endswith("/"):
        root_prefix += "/"

    proc = subprocess.run(
        ["lizard", "--csv"] + abs_files,
        capture_output=True,
        text=True,
        check=False,
    )

    csv_output = proc.stdout.strip().replace(root_prefix, "")
    findings = _parse_csv(csv_output)

    return {
        "raw_output": {
            "commit": {"hash": commit_sha},
            "lizard_csv": csv_output,
            "files_analyzed": files,
        },
        "findings": findings,
        "summary": f"{len(findings)} functions analyzed",
    }


def _parse_csv(csv_text: str) -> List[Dict[str, Any]]:
    """Parse lizard CSV into findings."""
    if not csv_text:
        return []

    findings = []
    for line in csv_text.strip().split("\n"):
        if line.lower().startswith("nloc"):
            continue
        parts = line.split(",")
        if len(parts) < 11:
            continue
        try:
            ccn = int(parts[1])
            findings.append({
                "file": parts[6].strip('"'),
                "name": parts[7].strip('"'),
                "long_name": parts[8].strip('"'),
                "line": int(parts[9]),
                "end_line": int(parts[10]),
                "ccn": ccn,
                "nloc": int(parts[0]),
                "token": int(parts[2]),
                "parameter": int(parts[3]),
                "length": int(parts[4]),
                "location": parts[5].strip('"'),
                "severity": "error",  # threshold applied later by the reporter
                "message": f"CCN={ccn}",
            })
        except (ValueError, IndexError):
            continue

    return findings
