"""Pluggable analyzers for Gitrevio CI.

Each analyzer is a module in this package that exposes:
    NAME: str           — unique identifier (used as job_type in API)
    DESCRIPTION: str    — human-readable description
    EXTENSIONS: set     — file extensions this analyzer handles (e.g. {".py", ".go"})
    DEPS: list          — pip packages or CLI tools required

    def available() -> bool:
        Return True if the analyzer's dependencies are installed.

    def run(files: list[str], commit_sha: str, repo_root: Path) -> dict:
        Run analysis on the given files. Return a dict with:
            - "raw_output": Any   — raw data for Gitrevio API ingestion
            - "findings": list    — list of dicts, each with at least:
                  file, name, message, severity ("error"|"warning"|"info")
                  and any extra fields (ccn, nloc, line, etc.)
            - "summary": str      — one-line human-readable summary
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

# Registry of loaded analyzers
_registry: List[Any] = []


def discover():
    """Auto-discover all analyzer modules in this package."""
    global _registry
    if _registry:
        return _registry

    import importlib
    import pkgutil

    _registry = []
    package_path = Path(__file__).parent
    for _importer, name, _ispkg in pkgutil.iter_modules([str(package_path)]):
        if name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__package__}.{name}")
        if hasattr(mod, "NAME") and hasattr(mod, "run"):
            _registry.append(mod)

    return _registry


def get_available(requested: Optional[List[str]] = None) -> List[Any]:
    """Return analyzers that are available (deps installed) and optionally filtered by name."""
    all_analyzers = discover()
    available = [a for a in all_analyzers if a.available()]
    if requested is not None:
        requested_set = set(requested)
        available = [a for a in available if a.NAME in requested_set]
    return available


def list_all() -> List[Dict[str, Any]]:
    """List all known analyzers with their status."""
    return [
        {
            "name": a.NAME,
            "description": a.DESCRIPTION,
            "extensions": sorted(a.EXTENSIONS) if hasattr(a, "EXTENSIONS") else [],
            "available": a.available(),
            "deps": getattr(a, "DEPS", []),
        }
        for a in discover()
    ]
