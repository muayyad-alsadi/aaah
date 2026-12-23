"""In-process Ansible action plugin for aider_edit (Aider SEARCH/REPLACE blocks)."""

from __future__ import annotations

import os
from typing import Any

from ansible.plugins.action import ActionBase

from aaah.aider import run_aider_edit_batch


class ActionModule(ActionBase):
    TRANSFERS_FILES = False

    def run(self, tmp: Any = None, task_vars: Any = None) -> dict[str, Any]:
        super().run(tmp, task_vars)
        args = self._task.args or {}
        blocks: Any = args.get("blocks")
        if blocks is None:
            return {"failed": True, "msg": "aider_edit: pass 'blocks' (or '@blocks' raw block)"}
        validate = args.get("validate")
        autofix = bool(args.get("autofix", False))
        atomic = bool(args.get("atomic", True))
        show_diff = bool(self._play_context.diff) or os.environ.get("AAAH_DIFF") == "1"
        mode = "check" if self._play_context.check_mode else "apply"
        try:
            res = run_aider_edit_batch(
                blocks,
                mode=mode,
                validate=validate,
                autofix=autofix,
                atomic=atomic,
                show_diff=show_diff,
            )
        except Exception as exc:
            return {"failed": True, "msg": str(exc)}
        out: dict[str, Any] = {
            "changed": res["changed"] > 0,
            "changed_blocks": res["changed"],
        }
        if res["files"]:
            out["files"] = res["files"]
        if res["diffs"]:
            out["diff_text"] = "\n".join(res["diffs"])
        if res["notes"]:
            out["edit_notes"] = res["notes"]
        return out
