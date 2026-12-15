"""In-process Ansible action plugin for ast_restructure."""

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
            "lang": args.get("lang"),
            "pattern": args.get("pattern"),
            "goal": args.get("goal"),
            "args": args.get("args"),
            "imports": args.get("imports"),
            "script": args.get("script"),
            "paths": args.get("paths"),
            "root": args.get("root") or str(Path.cwd()),
            "check": bool(self._play_context.check_mode),
        }
        return run_role_helper(
            "ast_restructure/files/ast_restructure.py", req, show_diff=show_diff
        )
