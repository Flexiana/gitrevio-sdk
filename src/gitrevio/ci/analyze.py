#!/usr/bin/env python3
"""
Gitrevio CI Analyzer — modular code analysis for CI/CD pipelines.

Runs git_ls + git_stats (always) and any available analyzers (lizard, ruff,
eslint, go vet, etc.) on files modified in a commit. Produces JUnit XML
for CI display and raw JSON for Gitrevio API ingestion.

Usage:
    python analyze.py                              # analyze HEAD, auto-detect analyzers
    python analyze.py --commit abc123              # analyze specific commit
    python analyze.py --analyzers lizard,ruff      # run only these analyzers
    python analyze.py --list                       # list available analyzers
    python analyze.py --api-url https://...        # also POST to Gitrevio API
    python analyze.py --threshold 15               # CCN failure threshold (default: 15)

Environment variables:
    GITREVIO_API_URL        — API base URL (e.g. https://ingest.gitrev.io)
    GITREVIO_TOKEN          — authentication token
    GITREVIO_CUSTOMER       — customer slug
    GITREVIO_CCN_THRESHOLD  — cyclomatic complexity threshold (default: 15)
    GITREVIO_ANALYZERS      — comma-separated list of analyzers to run
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from gitrevio.ci.analyzers import get_available, list_all
from gitrevio.ci.junit_report import build_junit_xml

# ---------------------------------------------------------------------------
# File classification
# ---------------------------------------------------------------------------

TEST_PATTERNS = ("test", "spec", "__tests__")
DOC_PATTERNS = ("docs", "readme")
DOC_EXTENSIONS = (".md", ".rst")
CONFIG_EXTENSIONS = (".json", ".yml", ".yaml", ".ini", ".conf")
DEPENDENCY_FILES = (
    "package.json",
    "requirements.txt",
    "gemfile",
    "poetry.lock",
    "pipfile",
)

# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------


def _git(*args: str) -> str:
    """Run a git command and return stripped stdout."""
    result = subprocess.run(
        ["git"] + list(args),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _repo_root() -> Path:
    return Path(_git("rev-parse", "--show-toplevel"))


def _repo_url() -> str:
    try:
        return _git("config", "--get", "remote.origin.url")
    except subprocess.CalledProcessError:
        return ""


def _commit_metadata(commit_sha: str) -> Dict[str, str]:
    fmt = "%H%n%s%n%b%n%an%n%ae%n%aI"
    raw = _git("log", "-1", f"--pretty=format:{fmt}", commit_sha)
    lines = raw.split("\n", 5)
    return {
        "hash": lines[0],
        "title": lines[1],
        "message": lines[2] if len(lines) > 2 else "",
        "author_name": lines[3] if len(lines) > 3 else "",
        "author_email": lines[4] if len(lines) > 4 else "",
        "date": lines[5] if len(lines) > 5 else "",
    }


# ---------------------------------------------------------------------------
# Core jobs (always run)
# ---------------------------------------------------------------------------


def run_git_ls(commit_sha: str) -> List[str]:
    """List files modified in a commit."""
    raw = _git("diff-tree", "--no-commit-id", "--name-only", "-r", commit_sha)
    return raw.split("\n") if raw else []


def _classify_file(path: str) -> Dict[str, bool]:
    lower = path.lower()
    basename = lower.rsplit("/", 1)[-1]
    return {
        "test": any(k in lower for k in TEST_PATTERNS),
        "doc": any(k in lower for k in DOC_PATTERNS) or lower.endswith(DOC_EXTENSIONS),
        "config": lower.endswith(CONFIG_EXTENSIONS),
        "dependency": basename in DEPENDENCY_FILES,
    }


def run_git_stats(commit_sha: str) -> Dict[str, Any]:
    """Calculate commit statistics using git numstat."""
    meta = _commit_metadata(commit_sha)
    stats: Dict[str, Any] = {
        "commit": {
            "hash": meta["hash"],
            "message": meta["title"],
            "author": meta["author_name"],
            "date": meta["date"],
        },
        "overall": {
            "additions": 0, "deletions": 0, "files_changed": 0, "binary_files": 0,
        },
        "file_types": {},
        "folders": {},
        "special_changes": {"tests": 0, "docs": 0, "configs": 0, "dependencies": 0},
    }

    raw = _git("diff-tree", "--no-commit-id", "--numstat", "-r", commit_sha)
    if not raw:
        return stats

    for line in raw.split("\n"):
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added_str, deleted_str, filepath = parts[0], parts[1], parts[2]
        stats["overall"]["files_changed"] += 1

        if added_str == "-" or deleted_str == "-":
            stats["overall"]["binary_files"] += 1
            continue

        added, deleted = int(added_str), int(deleted_str)
        stats["overall"]["additions"] += added
        stats["overall"]["deletions"] += deleted

        if "." in filepath:
            ext = filepath.rsplit(".", 1)[-1].lower()
            stats["file_types"][ext] = stats["file_types"].get(ext, 0) + 1

        folder = filepath.split("/")[0] if "/" in filepath else "root"
        if folder not in stats["folders"]:
            stats["folders"][folder] = {"files": 0, "additions": 0, "deletions": 0}
        stats["folders"][folder]["files"] += 1
        stats["folders"][folder]["additions"] += added
        stats["folders"][folder]["deletions"] += deleted

        cats = _classify_file(filepath)
        if cats["test"]:
            stats["special_changes"]["tests"] += 1
        if cats["doc"]:
            stats["special_changes"]["docs"] += 1
        if cats["config"]:
            stats["special_changes"]["configs"] += 1
        if cats["dependency"]:
            stats["special_changes"]["dependencies"] += 1

    return stats


# ---------------------------------------------------------------------------
# Analyzer dispatch
# ---------------------------------------------------------------------------


def run_analyzers(
    modified_files: List[str],
    commit_sha: str,
    repo_root: Path,
    requested: Optional[List[str]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Run all applicable analyzers on modified files.

    Returns a dict keyed by analyzer NAME, each value is the analyzer's
    run() result (raw_output, findings, summary).
    """
    analyzers = get_available(requested)
    results = {}

    for analyzer in analyzers:
        # Filter files to those matching this analyzer's extensions
        matching = [
            f for f in modified_files
            if Path(f).suffix in analyzer.EXTENSIONS and (repo_root / f).is_file()
        ]
        if not matching:
            continue

        try:
            result = analyzer.run(matching, commit_sha, repo_root)
            results[analyzer.NAME] = result
            print(f"  {analyzer.NAME}: {result.get('summary', 'done')}", file=sys.stderr)
        except Exception as exc:
            print(f"  {analyzer.NAME}: ERROR — {exc}", file=sys.stderr)
            results[analyzer.NAME] = {
                "raw_output": {"error": str(exc)},
                "findings": [],
                "summary": f"error: {exc}",
            }

    return results


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def analyze(
    commit_sha: str = "HEAD",
    ccn_threshold: int = 15,
    requested_analyzers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run core git jobs + pluggable analyzers."""
    resolved = _git("rev-parse", commit_sha)
    meta = _commit_metadata(resolved)
    root = _repo_root()

    git_ls = run_git_ls(resolved)
    git_stats = run_git_stats(resolved)

    print(f"Analyzing commit {resolved[:8]} ({len(git_ls)} files modified)", file=sys.stderr)

    analyzer_results = run_analyzers(git_ls, resolved, root, requested_analyzers)

    return {
        "commit": meta,
        "git_ls": git_ls,
        "git_stats": git_stats,
        "analyzers": analyzer_results,
        "ccn_threshold": ccn_threshold,
    }


def build_api_payload(results: Dict[str, Any]) -> Dict[str, Any]:
    """Build the payload for POST /api/v1/commits."""
    meta = results["commit"]
    jobs = [
        {"job_type": "git_ls", "raw_output": results["git_ls"]},
        {"job_type": "git_stats", "raw_output": results["git_stats"]},
    ]
    for name, data in results.get("analyzers", {}).items():
        jobs.append({"job_type": name, "raw_output": data["raw_output"]})

    return {
        "commit_id": meta["hash"],
        "title": meta["title"],
        "message": meta["message"],
        "committed_date": meta["date"],
        "git_author_name": meta["author_name"],
        "git_author_email": meta["author_email"],
        "repo_link": _repo_url(),
        "jobs": jobs,
    }


def post_to_api(api_url: str, token: str, customer: str, payload: Dict[str, Any]) -> bool:
    """POST results to the Gitrevio API."""
    import requests

    url = f"{api_url.rstrip('/')}/api/v1/commits"
    resp = requests.post(
        url,
        json=payload,
        headers={"token": token, "customer-name": customer},
        timeout=30,
    )
    if resp.ok:
        print(f"Gitrevio API: ingested commit {payload['commit_id'][:8]}", file=sys.stderr)
        return True
    else:
        print(f"Gitrevio API error {resp.status_code}: {resp.text}", file=sys.stderr)
        return False


def main():
    parser = argparse.ArgumentParser(
        description="Gitrevio CI Analyzer — modular code analysis for CI/CD pipelines"
    )
    parser.add_argument("--commit", default="HEAD", help="Commit SHA (default: HEAD)")
    parser.add_argument("--threshold", type=int, default=None, help="CCN failure threshold (default: 15)")
    parser.add_argument("--analyzers", default=None, help="Comma-separated analyzer names (default: auto-detect)")
    parser.add_argument("--list", action="store_true", help="List available analyzers and exit")
    parser.add_argument("--api-url", default=None, help="Gitrevio API URL")
    parser.add_argument("--token", default=None, help="Gitrevio API token")
    parser.add_argument("--customer", default=None, help="Gitrevio customer slug")
    parser.add_argument("--output-dir", default=".", help="Directory for output files")
    args = parser.parse_args()

    # List mode
    if args.list:
        for a in list_all():
            status = "available" if a["available"] else f"missing deps: {', '.join(a['deps'])}"
            exts = ", ".join(a["extensions"]) if a["extensions"] else "all"
            print(f"  {a['name']:20s} {exts:30s} [{status}]")
            print(f"    {a['description']}")
        return

    # Resolve from env vars
    api_url = args.api_url or os.getenv("GITREVIO_API_URL", "")
    token = args.token or os.getenv("GITREVIO_TOKEN", "")
    customer = args.customer or os.getenv("GITREVIO_CUSTOMER", "")
    threshold = args.threshold or int(os.getenv("GITREVIO_CCN_THRESHOLD", "15"))
    output_dir = Path(args.output_dir)

    requested = None
    analyzers_env = args.analyzers or os.getenv("GITREVIO_ANALYZERS", "")
    if analyzers_env:
        requested = [a.strip() for a in analyzers_env.split(",") if a.strip()]

    # Run analysis
    results = analyze(args.commit, ccn_threshold=threshold, requested_analyzers=requested)

    # Write raw JSON
    json_path = output_dir / "gitrevio-results.json"
    with open(json_path, "w") as f:
        json.dump(results, f, indent=2, default=str)
    print(f"Raw results: {json_path}", file=sys.stderr)

    # Write JUnit XML
    junit_path = output_dir / "gitrevio-junit.xml"
    xml = build_junit_xml(results, threshold=threshold)
    with open(junit_path, "w") as f:
        f.write(xml)
    print(f"JUnit report: {junit_path}", file=sys.stderr)

    # POST to API if configured
    if api_url and token and customer:
        payload = build_api_payload(results)
        post_to_api(api_url, token, customer, payload)
    elif api_url:
        print("WARNING: --api-url set but --token or --customer missing, skipping API upload", file=sys.stderr)

    # Exit with failure if any analyzer reported errors
    has_failures = False
    for name, data in results.get("analyzers", {}).items():
        errors = [f for f in data.get("findings", []) if f.get("severity") == "error"]
        if name == "lizard":
            errors = [f for f in data.get("findings", []) if f.get("ccn", 0) > threshold]
        if errors:
            print(f"{name}: {len(errors)} issue(s)", file=sys.stderr)
            has_failures = True

    if has_failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
