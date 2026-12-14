"""In-process Ansible action plugin for go_refactor."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ansible.plugins.action import ActionBase

from aaah.fast import run_role_helper


class ActionModule(ActionBase):
    TRANSFERS_FILES = False

    def run(self, tmp: Any = None, task_vars: Any = None) -> dict[str, Any]:
        super().run(tmp, task_vars)
        args = self._task.args or {}
        show_diff = bool(self._play_context.diff) or os.environ.get("AAAH_DIFF") == "1"
        req = {
            "op": args.get("op"),
            "path": args.get("path"),
            "symbol": args.get("symbol"),
            "to": args.get("to"),
            "lines": args.get("lines"),
            "expr": args.get("expr"),
            "root": args.get("root") or str(Path.cwd()),
            "check": bool(self._play_context.check_mode),
            "want_diff": show_diff,
        }
        return run_role_helper(
            "go_refactor/files/go_refactor.py", req, show_diff=show_diff
        )
