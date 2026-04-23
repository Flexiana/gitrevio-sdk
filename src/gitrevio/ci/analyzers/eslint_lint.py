"""ESLint analyzer — JavaScript/TypeScript linting."""

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List

NAME = "eslint"
DESCRIPTION = "JavaScript/TypeScript linting (ESLint)"
EXTENSIONS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
DEPS = ["eslint"]


def available() -> bool:
    """Check if eslint is installed (globally or via npx)."""
    try:
        subprocess.run(["npx", "eslint", "--version"], capture_output=True, check=False, timeout=10)
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def run(files: List[str], commit_sha: str, repo_root: Path) -> Dict[str, Any]:
    """Run eslint on the given JS/TS files."""
    abs_files = [str(repo_root / f) for f in files]
    root_prefix = str(repo_root)
    if not root_prefix.endswith("/"):
        root_prefix += "/"

    proc = subprocess.run(
        ["npx", "eslint", "--format=json", "--no-error-on-unmatched-pattern"] + abs_files,
        capture_output=True,
        text=True,
        check=False,
        cwd=str(repo_root),
    )

    findings = []
    try:
        results = json.loads(proc.stdout) if proc.stdout.strip() else []
        for file_result in results:
            filepath = file_result.get("filePath", "").replace(root_prefix, "")
            for msg in file_result.get("messages", []):
                findings.append({
                    "file": filepath,
                    "name": msg.get("ruleId", "unknown"),
                    "line": msg.get("line", 0),
                    "message": msg.get("message", ""),
                    "severity": "error" if msg.get("severity", 0) == 2 else "warning",
                })
    except json.JSONDecodeError:
        pass

    return {
        "raw_output": {"findings_count": len(findings)},
        "findings": findings,
        "summary": f"{len(findings)} issues found by ESLint",
    }
