"""In-process Ansible action plugin for text_replace (zero subprocess spawns)."""

from __future__ import annotations

import os
from typing import Any

from ansible.plugins.action import ActionBase

from aaah.fast import run_text_replace_batch


class ActionModule(ActionBase):
    TRANSFERS_FILES = False

    def run(self, tmp: Any = None, task_vars: Any = None) -> dict[str, Any]:
        super().run(tmp, task_vars)
        args = self._task.args or {}
        edits: Any = args.get("edits")
        if edits is None and ("old_text" in args or "old" in args):
            single: dict[str, Any] = {}
            for key in ("path", "old_text", "new_text", "old", "new", "validate", "replace_all"):
                if key in args:
                    single[key] = args[key]
            edits = [single]
        validate = args.get("validate")
        autofix = bool(args.get("autofix", False))
        atomic = bool(args.get("atomic", True))
        show_diff = bool(self._play_context.diff) or os.environ.get("AAAH_DIFF") == "1"
        mode = "check" if self._play_context.check_mode else "apply"
        try:
            res = run_text_replace_batch(
                edits,
                mode=mode,
                validate=validate,
                autofix=autofix,
                atomic=atomic,
                show_diff=show_diff,
                default_path=args.get("path"),
                replace_all=bool(args.get("replace_all", False)),
            )
        except Exception as exc:
            return {"failed": True, "msg": str(exc)}
        out: dict[str, Any] = {
            "changed": res["changed"] > 0,
            "changed_edits": res["changed"],
        }
        if res["files"]:
            out["files"] = res["files"]
        if res["diffs"]:
            out["diff_text"] = "\n".join(res["diffs"])
        return out
