#!/usr/bin/env python3
"""Run a rope Restructure pattern rewrite from a JSON request on stdin."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from rope.base.project import Project
from rope.refactor.restructure import Restructure


class RestructureError(Exception):
    """Raised when a restructure request is invalid."""


def _require_str(req: dict[str, Any], key: str) -> str:
    """Return a non-empty string field from req or raise RestructureError."""
    val = req.get(key)
    if not isinstance(val, str) or not val.strip():
        raise RestructureError(f"py_restructure requires {key!r}")
    return val


def _rel_path(root: Path, raw_path: str) -> str:
    """Return raw_path relative to root in POSIX format."""
    p = Path(raw_path)
    full = p.resolve() if p.is_absolute() else (root / p).resolve()
    try:
        return full.relative_to(root).as_posix()
    except ValueError as exc:
        raise RestructureError(f"{raw_path!r} is outside root {root}") from exc


def run(req: dict[str, Any]) -> dict[str, Any]:
    """Execute one restructure request and return {'changed': bool, 'diff': str}."""
    pattern = _require_str(req, "pattern")
    goal = _require_str(req, "goal")
    args = req.get("args")
    imports = req.get("imports")
    paths = req.get("paths")
    root = Path(req.get("root") or Path.cwd()).resolve()
    check_mode = bool(req.get("check", False))

    project = Project(
        str(root),
        ropefolder=None,
        ignored_resources=[
            ".git",
            ".hg",
            ".svn",
            "__pycache__",
            ".venv",
            "venv",
            "node_modules",
            "build",
            "dist",
            "*.egg-info",
            ".mypy_cache",
            ".pytest_cache",
            ".ruff_cache",
            ".tox",
        ],
    )
    try:
        resources = None
        if paths:
            resources = [project.get_file(_rel_path(root, p)) for p in paths]
        restructuring = Restructure(
            project,
            pattern,
            goal,
            args=args,
            imports=imports,
        )
        changes = restructuring.get_changes(resources=resources)
        if changes is None or not changes.changes:
            return {"changed": False, "diff": ""}
        diff = changes.get_description()
        if not check_mode:
            project.do(changes)
        return {"changed": True, "diff": diff}
    finally:
        project.close()


def main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        result = run(req)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"py_restructure: {exc}\n")
        return 1
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
