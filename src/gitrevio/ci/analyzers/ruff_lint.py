"""Ruff linter — fast Python linting."""

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List

NAME = "ruff"
DESCRIPTION = "Python linting (ruff)"
EXTENSIONS = {".py"}
DEPS = ["ruff"]


def available() -> bool:
    """Check if ruff is installed."""
    try:
        subprocess.run(["ruff", "version"], capture_output=True, check=False)
        return True
    except FileNotFoundError:
        return False


def run(files: List[str], commit_sha: str, repo_root: Path) -> Dict[str, Any]:
    """Run ruff on the given Python files."""
    abs_files = [str(repo_root / f) for f in files]
    root_prefix = str(repo_root)
    if not root_prefix.endswith("/"):
        root_prefix += "/"

    proc = subprocess.run(
        ["ruff", "check", "--output-format=json"] + abs_files,
        capture_output=True,
        text=True,
        check=False,
    )

    findings = []
    try:
        issues = json.loads(proc.stdout) if proc.stdout.strip() else []
        for issue in issues:
            filename = issue.get("filename", "")
            findings.append({
                "file": filename.replace(root_prefix, ""),
                "name": issue.get("code", ""),
                "line": issue.get("location", {}).get("row", 0),
                "message": issue.get("message", ""),
                "severity": "warning" if issue.get("code", "").startswith("W") else "error",
            })
    except json.JSONDecodeError:
        pass

    return {
        "raw_output": {"findings_count": len(findings)},
        "findings": findings,
        "summary": f"{len(findings)} issues found by ruff",
    }
