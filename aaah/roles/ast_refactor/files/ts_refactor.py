#!/usr/bin/env python3
"""Run a JS/TS refactoring via ts_refactor.mjs from a JSON request."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

_SCRIPT = Path(__file__).resolve().with_name("ts_refactor.mjs")


class RefactorError(RuntimeError):
    """Raised when a JS/TS refactor request fails or cannot be executed."""


def run(req: dict[str, Any]) -> dict[str, Any]:
    """Execute one JS/TS refactoring request and return {'changed': bool, 'diff': str}."""
    node = shutil.which("node")
    if node is None:
        raise RefactorError(
            "node executable not found in PATH; install Node.js to use JS/TS refactoring"
        )

    proc = subprocess.run(
        [node, str(_SCRIPT)],
        input=json.dumps(req),
        text=True,
        capture_output=True,
        check=False,
    )

    stdout = proc.stdout.strip()
    data: Any = None
    if stdout:
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError as exc:
            if proc.returncode != 0:
                msg = proc.stderr.strip() or stdout
                raise RefactorError(msg) from exc
            raise RefactorError(f"invalid JSON from ts_refactor.mjs: {stdout}") from exc

    if proc.returncode != 0:
        if isinstance(data, dict) and data.get("error"):
            raise RefactorError(str(data["error"]))
        msg = proc.stderr.strip() or stdout or f"ts_refactor.mjs exited with code {proc.returncode}"
        raise RefactorError(msg)

    if not isinstance(data, dict):
        raise RefactorError(f"unexpected output from ts_refactor.mjs: {stdout!r}")
    if "error" in data:
        raise RefactorError(str(data["error"]))

    return {
        "changed": bool(data.get("changed", False)),
        "diff": str(data.get("diff", "")),
    }


def main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        result = run(req)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"ts_refactor: {exc}\n")
        return 1
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
