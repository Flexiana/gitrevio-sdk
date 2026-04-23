"""Go vet analyzer — runs `go vet` for static analysis on Go files."""

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List

NAME = "go_vet"
DESCRIPTION = "Go static analysis (go vet)"
EXTENSIONS = {".go"}
DEPS = ["go"]


def available() -> bool:
    """Check if Go is installed."""
    try:
        subprocess.run(["go", "version"], capture_output=True, check=False)
        return True
    except FileNotFoundError:
        return False


def run(files: List[str], commit_sha: str, repo_root: Path) -> Dict[str, Any]:
    """Run go vet on packages containing the modified files."""
    # Find unique package directories
    packages = set()
    for f in files:
        pkg_dir = str((repo_root / f).parent)
        if (Path(pkg_dir)).is_dir():
            packages.add(pkg_dir)

    if not packages:
        return {"raw_output": [], "findings": [], "summary": "No Go packages to analyze"}

    findings = []
    for pkg in sorted(packages):
        proc = subprocess.run(
            ["go", "vet", "./..."],
            capture_output=True,
            text=True,
            check=False,
            cwd=pkg,
        )
        # go vet outputs to stderr
        for line in proc.stderr.strip().split("\n"):
            if not line or line.startswith("#"):
                continue
            # Format: file.go:line:col: message
            parts = line.split(":", 3)
            if len(parts) >= 4:
                rel_file = parts[0]
                try:
                    line_no = int(parts[1])
                except ValueError:
                    line_no = 0
                msg = parts[3].strip() if len(parts) > 3 else parts[2].strip()
                findings.append({
                    "file": rel_file,
                    "name": "go_vet",
                    "line": line_no,
                    "message": msg,
                    "severity": "warning",
                })

    return {
        "raw_output": {"findings_count": len(findings)},
        "findings": findings,
        "summary": f"{len(findings)} issues found by go vet",
    }
